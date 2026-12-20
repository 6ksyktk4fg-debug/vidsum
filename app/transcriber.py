import glob
import html
import json
import logging
import os
import re
import secrets
import subprocess
import tempfile
import threading
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlparse

from .config import settings

log = logging.getLogger('vidsum.transcriber')

WORK_DIR = '/tmp/whisper'
os.makedirs(WORK_DIR, exist_ok=True)

PLATFORMS = (
    ('youtube.com', 'YouTube'), ('youtu.be', 'YouTube'),
    ('tiktok.com', 'TikTok'),
    ('instagram.com', 'Instagram'),
    ('facebook.com', 'Facebook'), ('fb.watch', 'Facebook'),
    ('x.com', 'X'), ('twitter.com', 'X'),
    ('twitch.tv', 'Twitch'),
)
BOT_MARKERS = ('sign in to confirm', 'not a bot', 'captcha')
PROXY_MARKERS = ('proxy authentication required', 'unable to connect to proxy',
                 'tunnel connection failed', 'proxyerror')
_CREDS_RE = re.compile(r'://[^@/\s]+@')
MIN_SUB_CHARS = 40


def _redact(text):
    return _CREDS_RE.sub('://***@', text or '')


def _proxy_for(platform):
    if not settings.yt_proxy:
        return None
    if platform != 'YouTube' and not settings.yt_proxy_all:
        return None
    # Une session par vidéo : même IP pour toute l'extraction
    # (les URL googlevideo sont liées à l'IP qui les a obtenues).
    return settings.yt_proxy.replace('{session}', secrets.token_hex(4))


class ExtractionError(Exception):
    pass


@dataclass
class Transcript:
    text: str
    title: str
    platform: str
    method: str
    duration: Optional[float]


def detect_platform(url):
    host = (urlparse(url).hostname or '').lower()
    for domain, name in PLATFORMS:
        if host == domain or host.endswith('.' + domain):
            return name
    return None


def _ytdlp_base(proxy=None):
    args = ['yt-dlp', '--no-playlist', '--no-warnings', '--ignore-config',
            '--js-runtimes', 'deno', '--extractor-retries', '3', '--retries', '2',
            '--socket-timeout', '30']
    if os.path.isfile(settings.cookies_path):
        args += ['--cookies', settings.cookies_path]
    if proxy:
        # --legacy-server-connect : évite SSLV3_ALERT_HANDSHAKE_FAILURE
        # avec certains proxies HTTP (CONNECT).
        args += ['--proxy', proxy, '--legacy-server-connect']
    return args


def _run(args, timeout):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ExtractionError('Délai dépassé pendant la récupération de la vidéo.')


def _fail(proc):
    err = _redact(proc.stderr).strip()
    low = err.lower()
    log.warning('yt-dlp a échoué (code %s): %s', proc.returncode, err[-500:])
    if any(m in low for m in PROXY_MARKERS):
        raise ExtractionError('Le proxy YouTube refuse la connexion : vérifiez YT_PROXY (identifiants, solde, format).')
    if any(m in low for m in BOT_MARKERS):
        raise ExtractionError('YouTube bloque temporairement ce serveur (vérification anti-robot). '
                              'Réessayez dans quelques minutes, ou déposez un fichier cookies.txt dans /data/.')
    if 'private' in low or 'login required' in low or 'log in' in low:
        raise ExtractionError('Cette vidéo est privée ou nécessite une connexion (un cookies.txt dans /data/ peut aider).')
    if 'unsupported url' in low:
        raise ExtractionError('Ce lien n’est pas reconnu comme une vidéo.')
    lines = [l for l in err.splitlines() if l.startswith('ERROR')] or err.splitlines()[-1:]
    detail = lines[-1][:300] if lines else 'erreur inconnue'
    raise ExtractionError('Impossible de récupérer la vidéo : ' + detail)


def parse_subtitles(raw):
    out = []
    recent = deque(maxlen=4)
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.isdigit() or '-->' in s:
            continue
        if s.startswith(('WEBVTT', 'Kind:', 'Language:', 'NOTE', 'STYLE')):
            continue
        s = html.unescape(re.sub(r'<[^>]+>', '', s))
        s = re.sub(r'\s+', ' ', s).strip()
        if not s or s in recent:
            continue
        recent.append(s)
        out.append(s)
    return ' '.join(out)


def _read_info(tmp):
    for path in glob.glob(os.path.join(tmp, '*.info.json')):
        try:
            with open(path, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return {}


def _sub_rank(path):
    parts = os.path.basename(path).lower().split('.')
    lang = parts[-2] if len(parts) >= 3 else ''
    lang_rank = 0 if lang.startswith('fr') else 1 if lang.startswith('en') else 2
    fmt_rank = 0 if path.endswith('.srt') else 1
    return (lang_rank, fmt_rank)


def _read_subtitles(tmp):
    files = [p for p in glob.glob(os.path.join(tmp, 'v.*')) if p.endswith(('.srt', '.vtt', '.ttml'))]
    for path in sorted(files, key=_sub_rank):
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                text = parse_subtitles(f.read())
        except OSError:
            continue
        if len(text) > MIN_SUB_CHARS:
            return text
    return ''


_model = None
_model_lock = threading.Lock()


def _get_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from faster_whisper import WhisperModel
                log.info('Chargement du modèle Whisper %s', settings.whisper_model)
                _model = WhisperModel(settings.whisper_model, device='cpu', compute_type='int8',
                                      cpu_threads=settings.whisper_threads)
    return _model


def _whisper(path):
    segments, _info = _get_model().transcribe(path, beam_size=1, vad_filter=True)
    return ' '.join(seg.text.strip() for seg in segments).strip()


_YOUTUBE_RE = re.compile(
    r'(?:[?&]v=|youtu\.be/|/shorts/|/embed/|/live/|/v/)([A-Za-z0-9_-]{11})'
)


def _youtube_id(url):
    m = _YOUTUBE_RE.search(url)
    return m.group(1) if m else None


def _youtube_transcript(url, proxy=None):
    """Tente l'API de transcripts YouTube (endpoint distinct de yt-dlp, moins
    souvent bloqué pour les IP de datacenter)."""
    vid = _youtube_id(url)
    if not vid:
        return None
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        kwargs = {}
        if proxy:
            from youtube_transcript_api.proxies import GenericProxyConfig
            kwargs['proxy_config'] = GenericProxyConfig(http_url=proxy, https_url=proxy)
        segments = list(YouTubeTranscriptApi(**kwargs).fetch(vid, languages=['fr', 'en']))
    except Exception as e:  # noqa: BLE001
        log.info('youtube-transcript-api indisponible (%s) : %s', vid, type(e).__name__)
        return None
    text = ' '.join(s.text.strip() for s in segments).strip()
    return text if len(text) > MIN_SUB_CHARS else None


def _best_effort_title(url, proxy=None):
    # 1) oEmbed YouTube : endpoint public léger, rarement bloqué
    try:
        import httpx
        r = httpx.get('https://www.youtube.com/oembed',
                      params={'url': url, 'format': 'json'}, timeout=10)
        if r.status_code == 200:
            title = (r.json().get('title') or '').strip()
            if title:
                return title
    except Exception:  # noqa: BLE001
        pass
    # 2) yt-dlp (peut être bloqué en 429)
    try:
        proc = _run(_ytdlp_base(proxy) + ['--skip-download', '--get-title', url], timeout=30)
        if proc.returncode == 0 and (proc.stdout or '').strip():
            return proc.stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return 'Vidéo YouTube'


def extract(url, on_stage: Callable[[str], None] = lambda s: None):
    platform = detect_platform(url) or 'Autre'
    proxy = _proxy_for(platform)
    if proxy:
        log.info('Extraction %s via proxy', platform)

    # YouTube : l'API de transcripts est moins souvent bloquée que yt-dlp.
    # On la tente en premier ; en cas d'échec, on retombe sur yt-dlp / Whisper.
    if platform == 'YouTube':
        yt_text = _youtube_transcript(url, proxy)
        if yt_text:
            return Transcript(yt_text, _best_effort_title(url, proxy), 'YouTube', 'sous-titres', None)

    with tempfile.TemporaryDirectory(dir=WORK_DIR) as tmp:
        proc = _run(_ytdlp_base(proxy) + [
            '--skip-download', '--write-info-json',
            '--write-auto-subs', '--write-subs',
            '--sub-langs', 'fr.*,fr,en.*,en',
            '--sub-format', 'srt/vtt/ttml', '--convert-subs', 'srt',
            '-o', os.path.join(tmp, 'v.%(ext)s'), url,
        ], timeout=180)
        info = _read_info(tmp)
        if proc.returncode != 0 and not info:
            _fail(proc)
        title = (info.get('title') or 'Vidéo sans titre').strip()
        duration = info.get('duration')

        text = _read_subtitles(tmp)
        if text:
            return Transcript(text, title, platform, 'sous-titres', duration)

        if duration and duration > settings.max_whisper_minutes * 60:
            raise ExtractionError(
                f'Pas de sous-titres et vidéo trop longue pour la transcription locale '
                f'({int(duration // 60)} min, limite {settings.max_whisper_minutes} min).')

        on_stage('downloading')
        proc = _run(_ytdlp_base(proxy) + [
            '-f', 'bestaudio/best', '-x', '--audio-format', 'mp3', '--audio-quality', '5',
            '--max-filesize', '150m',
            '-o', os.path.join(tmp, 'a.%(ext)s'), url,
        ], timeout=900)
        audio = glob.glob(os.path.join(tmp, 'a.mp3'))
        if not audio:
            if proc.returncode != 0:
                _fail(proc)
            raise ExtractionError('Audio introuvable ou fichier supérieur à 150 Mo.')

        on_stage('transcribing')
        text = _whisper(audio[0])
        if len(text) < 20:
            raise ExtractionError('Aucune parole détectée dans cette vidéo.')
        return Transcript(text, title, platform, 'whisper', duration)
