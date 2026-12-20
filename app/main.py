import hmac
import logging
import threading
import time
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db
from .config import settings
from .modes import MODES, public_modes
from .summarizer import SummarizeError, summarize
from .transcriber import ExtractionError, detect_platform, extract

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
log = logging.getLogger('vidsum')

STATIC_DIR = Path(__file__).resolve().parent.parent / 'static'
PREFIX = settings.path_prefix
if PREFIX and not PREFIX.startswith('/'):
    PREFIX = '/' + PREFIX
WORDS_PER_MINUTE = 160
JOB_TTL_SECONDS = 3600

# Pas de service worker : ce fichier ne sert qu'à désinstaller un éventuel ancien SW.
SW_JS = '''self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.map((k) => caches.delete(k)));
    await self.registration.unregister();
    const clients = await self.clients.matchAll({ type: 'window' });
    clients.forEach((c) => c.navigate(c.url));
  })());
});
'''

db.init_db()
_INDEX_HTML = (STATIC_DIR / 'index.html').read_text(encoding='utf-8')

api = FastAPI(title='VidSum', docs_url=None, redoc_url=None, openapi_url=None)
api.mount('/static', StaticFiles(directory=str(STATIC_DIR)), name='static')

# Un seul traitement à la fois : Whisper occupe les 2 CPU du conteneur.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='vidsum')
_jobs = {}
_jobs_lock = threading.Lock()
# Dédup par URL : un clavier peut émettre la même requête plusieurs fois (retries du
# backend, double tap) et chaque tour coûte une extraction + Whisper + DeepSeek.
_inflight = {}          # (url normalisée, mode) -> job en cours
_recent_cache = {}      # (url normalisée, mode) -> (timestamp, résumé)
_CACHE_TTL = 6 * 3600


def _norm_url(url: str) -> str:
    """URL canonique : YouTube -> `watch?v=ID`, retrait des paramètres de signature/traçage."""
    try:
        p = urlparse(url)
    except ValueError:
        return url
    host = (p.hostname or '').lower()
    qs = dict(parse_qsl(p.query))
    vid = None
    if host.endswith('youtu.be'):
        vid = p.path.strip('/').split('/')[0] or None
    elif 'youtube.com' in host:
        vid = qs.get('v')
        if not vid and '/shorts/' in p.path:
            vid = p.path.split('/shorts/')[1].split('/')[0]
    if vid:
        return f'https://www.youtube.com/watch?v={vid}'
    drop = {'is', 'si', 'feature', 'pp', 'list', 'index', 't', 'fbclid', 'igshid', 'mibextid'}
    kept = {k: v for k, v in qs.items() if k not in drop and not k.startswith('utm_')}
    return urlunparse((p.scheme, p.netloc, p.path, '', urlencode(kept), ''))


def _cached_summary(norm: str, mode: str):
    """Résumé déjà calculé pour cette URL (mémoire puis base), ou None."""
    key = (norm, mode)
    hit = _recent_cache.get(key)
    now = time.time()
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]
    try:
        rows = db.history(60)
    except Exception:  # noqa: BLE001
        return None
    for row in rows:
        if row.get('mode') != mode:
            continue
        if _norm_url(row.get('url') or '') != norm:
            continue
        if now - (row.get('created_at') or 0) > _CACHE_TTL:
            break
        summary = row.get('summary') or ''
        if summary:
            _recent_cache[key] = (row.get('created_at') or now, summary)
            return summary
    return None


class SummarizeIn(BaseModel):
    url: str = ''
    mode: str = 'keypoints'


def _require_token(request: Request):
    if not settings.app_token:
        return
    given = request.headers.get('x-app-token', '')
    if not hmac.compare_digest(given.encode(), settings.app_token.encode()):
        raise HTTPException(status_code=401, detail='Code d’accès requis.')


def _validate(body: SummarizeIn):
    url = body.url.strip()
    if not url:
        raise HTTPException(400, 'Collez un lien vidéo.')
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise HTTPException(400, 'Lien invalide : il doit commencer par http:// ou https://.')
    if not detect_platform(url):
        raise HTTPException(400, 'Plateforme non prise en charge (YouTube, TikTok, Instagram, Facebook, X, Twitch).')
    if body.mode not in MODES:
        raise HTTPException(400, 'Mode de résumé inconnu.')
    return url, body.mode


def _process(url, mode, on_stage=lambda stage: None):
    on_stage('extracting')
    tr = extract(url, on_stage=on_stage)
    on_stage('summarizing')
    summary = summarize(tr.text, mode, tr.title)
    minutes = round(len(tr.text.split()) / WORDS_PER_MINUTE, 1)
    result = {
        'summary': summary, 'title': tr.title, 'platform': tr.platform, 'method': tr.method,
        'minutes_saved': minutes, 'transcript_len': len(tr.text), 'mode': mode,
    }
    try:
        db.add_summary(url, tr.title, tr.platform, mode, tr.method, summary, len(tr.text), minutes)
    except Exception:
        log.exception('Écriture SQLite impossible')
    _recent_cache[(_norm_url(url), mode)] = (time.time(), summary)
    return result


def _run_job(job):
    job['status'] = 'running'

    def set_stage(stage):
        job['stage'] = stage

    try:
        job['result'] = _process(job['url'], job['mode'], set_stage)
        job['status'] = 'done'
    except (ExtractionError, SummarizeError) as e:
        job['error'] = str(e)
        job['status'] = 'error'
    except Exception:
        log.exception('Échec du traitement de %s', job['url'])
        job['error'] = 'Erreur interne pendant le traitement. Consultez les logs du conteneur.'
        job['status'] = 'error'
    finally:
        job['finished'] = time.time()
        with _jobs_lock:
            for key, value in list(_inflight.items()):
                if value is job:
                    _inflight.pop(key, None)


def _gc_jobs():
    now = time.time()
    with _jobs_lock:
        old = [k for k, v in _jobs.items() if v.get('finished') and now - v['finished'] > JOB_TTL_SECONDS]
        for k in old:
            _jobs.pop(k, None)


@api.get('/health')
def health():
    return {'status': 'ok'}


def _require_quick_token(request: Request):
    """Jeton de la route /q : `?t=QUICK_TOKEN` (repli APP_TOKEN), comparé à temps constant."""
    if not settings.app_token and not settings.quick_token:
        return
    given = request.query_params.get('t', '')
    for expected in (settings.quick_token, settings.app_token):
        if expected and given and hmac.compare_digest(given.encode(), expected.encode()):
            return
    raise HTTPException(status_code=401, detail='Code d’accès requis.')


def _tg_send(text: str):
    """Pousse un texte dans Telegram (découpé), best effort, jamais bloquant."""
    if not (settings.notify_tg_token and settings.notify_tg_chat):
        return
    chunks, cur = [], ''
    for para in (text or '').split('\n'):
        if len(cur) + len(para) + 1 > 3800:
            chunks.append(cur)
            cur = para
        else:
            cur = f'{cur}\n{para}' if cur else para
    if cur:
        chunks.append(cur)
    for chunk in chunks:
        data = urllib.parse.urlencode({
            'chat_id': settings.notify_tg_chat,
            'text': chunk,
            'disable_web_page_preview': 'true',
        }).encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{settings.notify_tg_token}/sendMessage",
            data=data, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                resp.read()
        except Exception as exc:  # noqa: BLE001
            log.warning('Notification Telegram impossible : %s', exc)
            return


def _notify_later(job):
    """Le clavier est parti : on pousse le résumé (ou l'erreur) dans Telegram."""
    while job['status'] not in ('done', 'error'):
        time.sleep(1.0)
    if job['status'] == 'done':
        res = job['result'] or {}
        head = f"📝 VidSum — {res.get('title') or 'résumé'}\n\n"
        _tg_send(head + (res.get('summary') or ''))
    else:
        _tg_send(f"⚠ VidSum — échec du résumé\n{job.get('error') or ''}")


@api.get('/q')
def quick_summary(request: Request):
    """Résumé VidSum pour un clavier / Raccourci iOS.

    `GET /q?t=<jeton>&u=<lien>[&mode=keypoints][&wait=25]` -> `text/plain`.
    Un clavier abandonne en quelques dizaines de secondes : si le résumé n'est pas prêt
    dans `wait`, on confirme immédiatement et le résumé complet part dans Telegram.
    """
    _require_quick_token(request)
    params = request.query_params
    raw = (params.get('u') or params.get('url') or '').strip()
    mode = params.get('mode') or 'keypoints'
    try:
        wait = float(params.get('wait') or settings.quick_wait)
    except ValueError:
        wait = float(settings.quick_wait)
    wait = max(0.0, min(wait, 90.0))
    url, mode = _validate(SummarizeIn(url=raw, mode=mode))
    norm = _norm_url(url)
    headers0 = {'Cache-Control': 'no-store'}
    cached = _cached_summary(norm, mode)
    if cached:
        log.info('Clavier : cache pour %s (%s car.)', norm[:70], len(cached))
        return Response(cached, media_type='text/plain; charset=utf-8', headers=headers0)
    _gc_jobs()
    key = (norm, mode)
    with _jobs_lock:
        job = _inflight.get(key)
        if job is not None and job['status'] in ('queued', 'running'):
            log.info('Clavier : job %s déjà en cours pour %s -> attente partagée',
                     job['id'][:8], norm[:70])
        else:
            job = {'id': uuid.uuid4().hex, 'url': url, 'mode': mode, 'status': 'queued',
                   'stage': 'queued', 'result': None, 'error': None, 'finished': None}
            _jobs[job['id']] = job
            _inflight[key] = job
            _executor.submit(_run_job, job)
            log.info('Clavier : job %s (%s, mode=%s, attente=%ss)',
                     job['id'][:8], url[:80], mode, wait)
    deadline = time.time() + wait
    while time.time() < deadline and job['status'] not in ('done', 'error'):
        time.sleep(0.25)
    headers = {'Cache-Control': 'no-store'}
    if job['status'] == 'done':
        summary = (job['result'] or {}).get('summary') or ''
        log.info('Clavier : job %s rendu au clavier (%s car.)', job['id'][:8], len(summary))
        return Response(summary, media_type='text/plain; charset=utf-8', headers=headers)
    if job['status'] == 'error':
        log.info('Clavier : job %s en erreur : %s', job['id'][:8], job.get('error'))
        return Response(f"⚠ {job.get('error') or 'échec du résumé'}",
                        media_type='text/plain; charset=utf-8', headers=headers)
    threading.Thread(target=_notify_later, args=(job,), daemon=True).start()
    log.info('Clavier : job %s non prêt en %ss -> notification Telegram', job['id'][:8], wait)
    return Response("⏳ Résumé en cours (vidéo longue) — il arrive dans Telegram dès qu'il est prêt.",
                    media_type='text/plain; charset=utf-8', headers=headers)


@api.get('/api/modes')
def get_modes():
    return public_modes()


@api.post('/api/summarize')
def summarize_sync(body: SummarizeIn, request: Request):
    _require_token(request)
    url, mode = _validate(body)
    try:
        return _executor.submit(_process, url, mode).result()
    except ExtractionError as e:
        raise HTTPException(422, str(e))
    except SummarizeError as e:
        raise HTTPException(502, str(e))


@api.post('/api/jobs')
def create_job(body: SummarizeIn, request: Request):
    _require_token(request)
    url, mode = _validate(body)
    _gc_jobs()
    job = {'id': uuid.uuid4().hex, 'url': url, 'mode': mode, 'status': 'queued', 'stage': 'queued',
           'result': None, 'error': None, 'finished': None}
    with _jobs_lock:
        _jobs[job['id']] = job
    _executor.submit(_run_job, job)
    return {'job_id': job['id']}


@api.get('/api/jobs/{job_id}')
def get_job(job_id: str, request: Request):
    _require_token(request)
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, 'Tâche introuvable (le serveur a peut-être redémarré). Relancez le résumé.')
    return {k: job[k] for k in ('status', 'stage', 'result', 'error')}


@api.get('/api/history')
def get_history(request: Request):
    _require_token(request)
    return db.history(30)


@api.get('/api/stats')
def get_stats(request: Request):
    _require_token(request)
    return db.stats()


@api.get('/', response_class=HTMLResponse)
def index():
    # <base> fixe la résolution des chemins relatifs, que le reverse proxy retire le préfixe ou non.
    return HTMLResponse(_INDEX_HTML.replace('<!--BASE-->', f"<base href='{PREFIX}/'>"))


@api.get('/manifest.json')
def manifest():
    return FileResponse(STATIC_DIR / 'manifest.json', media_type='application/manifest+json')


@api.get('/sw.js')
def service_worker():
    return Response(SW_JS, media_type='application/javascript')


class _StripPrefixMiddleware:
    '''Retire PATH_PREFIX du chemin. root_path n'est volontairement PAS défini :
    avec Starlette récent, un root_path absent du path casse le montage /static.'''

    def __init__(self, app, prefix=''):
        self.app = app
        self.prefix = (prefix or '').rstrip('/')

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and self.prefix:
            path = scope.get('path', '')
            if path == self.prefix:
                if scope.get('method') in ('GET', 'HEAD'):
                    qs = scope.get('query_string', b'')
                    location = self.prefix + '/' + ('?' + qs.decode('latin-1') if qs else '')
                    await send({'type': 'http.response.start', 'status': 308,
                                'headers': [(b'location', location.encode('latin-1')), (b'content-length', b'0')]})
                    await send({'type': 'http.response.body', 'body': b''})
                    return
                scope = dict(scope, path='/')
            elif path.startswith(self.prefix + '/'):
                scope = dict(scope, path=path[len(self.prefix):])
        await self.app(scope, receive, send)


class _NoStoreMiddleware:
    '''Ajoute Cache-Control: no-store sur toutes les réponses HTTP (ASGI pur).'''

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message['type'] == 'http.response.start':
                drop = (b'cache-control', b'pragma', b'expires')
                headers = [(k, v) for k, v in message.get('headers', []) if k.lower() not in drop]
                headers += [(b'cache-control', b'no-store, must-revalidate'), (b'pragma', b'no-cache'), (b'expires', b'0')]
                message = dict(message, headers=headers)
            await send(message)

        await self.app(scope, receive, send_wrapper)


app = _NoStoreMiddleware(_StripPrefixMiddleware(api, PREFIX))
