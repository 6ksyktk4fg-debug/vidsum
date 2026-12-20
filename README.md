# VidSum

Résumé de vidéos en français, propulsé par transcription automatique + LLM.
PWA web (FastAPI) auto-hébergeable : collez une URL YouTube (ou autre plateforme
supportée par yt-dlp), VidSum récupère les sous-titres ou transcrit l'audio avec
Whisper, puis produit un résumé via une API compatible OpenAI (DeepSeek par défaut).

## Fonctionnalités

- **Résumé de vidéos** à partir de l'URL seule.
- **Deux voies d'extraction** :
  - sous-titres existants (rapide, quelques secondes) ;
  - transcription locale de l'audio avec faster-whisper (fallback automatique).
- **5 modes** : Analyse complète, Résumé, Ultra-court, Points clés, Traduction en français.
- **PWA installable** (manifest + icônes) et intégration iOS : raccourci de partage
  YouTube qui ouvre directement le résumé.
- **Historique** des résumés persisté en SQLite.
- **Route clavier / Raccourci iOS** (`GET /q`) protégée par jeton dédié, avec
  notification Telegram optionnelle en fin de traitement pour les vidéos longues.
- **Proxy optionnel** pour YouTube (blocages IP/datacenter).

## Architecture

```
app/
  main.py         API FastAPI, routes web/API, jobs asynchrones, notifications
  config.py       Configuration par variables d'environnement
  transcriber.py  Extraction : sous-titres YouTube / yt-dlp + faster-whisper
  summarizer.py   Appel LLM (API compatible OpenAI)
  modes.py        Prompts des 5 modes de résumé
  db.py           Persistance SQLite (historique)
static/           PWA : index.html, app.js, manifest, icônes
scripts/
  make_icons.py   Génération des icônes PWA (Pillow)
tests/            Tests pytest (fonctions pures, sans réseau ni Whisper)
```

Pipeline : URL → sous-titres (sinon audio → Whisper) → transcription →
LLM (mode choisi) → Markdown affiché dans la PWA.

## Prérequis

- Docker + Docker Compose (recommandé), ou Python 3.11+ pour un run local.
- Architecture x86_64 ou aarch64 (le Dockerfile télécharge Deno selon `uname -m`).
- Une clé d'API LLM compatible OpenAI (DeepSeek par défaut).
- CPU suffisant pour Whisper (modèle `base` par défaut ; 2 vCPU / 2 Go RAM fonctionnent).

## Installation (Docker Compose)

```bash
cp .env.example .env
# éditez .env : renseignez au minimum DEEPSEEK_API_KEY et APP_TOKEN
docker compose up -d --build
```

L'application écoute sur `127.0.0.1:8084` (port interne 8080), sous le préfixe
de chemin défini par `PATH_PREFIX`. Prévoyez un reverse proxy
TLS devant (ex. `https://vidsum.example.com/vidsum/`).

## Lancement local (sans Docker)

```bash
pip install -r requirements.txt
DB_PATH=./data/app.db COOKIES_PATH=./data/cookies.txt uvicorn app.main:app --port 8080
```

ffmpeg et deno doivent être installés sur la machine (yt-dlp utilise deno comme
runtime JS). Le dossier `./data/` doit exister et être accessible en écriture.

## Configuration

| Variable | Défaut | Description |
|---|---|---|
| `DEEPSEEK_API_KEY` | — | Clé API LLM (obligatoire) |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | URL de base de l'API compatible OpenAI |
| `DEEPSEEK_MODEL` | `deepseek-chat` | Modèle de résumé |
| `WHISPER_MODEL` | `base` | Taille du modèle faster-whisper (`tiny`, `base`, `small`…) |
| `WHISPER_THREADS` | `2` | Threads CPU pour Whisper |
| `PATH_PREFIX` | vide (code) / `/vidsum` (Compose) | Préfixe de chemin derrière le reverse proxy |
| `APP_TOKEN` | vide | Code d'accès demandé par l'app (vide = ouverte à tous) |
| `MAX_WHISPER_MINUTES` | `90` | Durée max d'une vidéo transcrite par Whisper |
| `MAX_TRANSCRIPT_CHARS` | `30000` | Troncature de la transcription envoyée au LLM |
| `YT_PROXY` | vide | Proxy pour YouTube (`http://user:pass@host:port`, `{session}` optionnel) |
| `YT_PROXY_ALL` | `false` | `true` = proxy pour toutes les plateformes |
| `QUICK_TOKEN` | vide | Jeton de la route clavier `GET /q` (dédié, révocable) |
| `QUICK_WAIT` | `25` | Attente max (s) de la route clavier avant bascule Telegram |
| `NOTIFY_TG_TOKEN` / `NOTIFY_TG_CHAT` | vide | Notification Telegram du résumé terminé |
| `DB_PATH` | `/data/app.db` | Base SQLite (volume `./data`) |
| `COOKIES_PATH` | `/data/cookies.txt` | Cookies yt-dlp optionnels (vidéos avec restriction) |

## Utilisation

1. Ouvrez la PWA, entrez votre code d'accès si `APP_TOKEN` est défini.
2. Collez l'URL d'une vidéo, choisissez un mode, lancez.
3. Depuis YouTube sur mobile : configurez un raccourci de partage pointant vers
   `https://vidsum.example.com/vidsum/?url=<url encodée>` pour résumer en un geste.
4. L'historique des résumés reste disponible dans l'onglet dédié.

## API clavier / Raccourci iOS : `GET /q`

Retourne le résumé en `text/plain`, pensé pour un clavier ou un Raccourci iOS :

```
GET /q?t=<jeton>&u=<lien vidéo>[&mode=keypoints][&wait=25]
```

| Paramètre | Description |
|---|---|
| `t` | Jeton : `QUICK_TOKEN` (repli `APP_TOKEN`). Obligatoire si l'un des deux est défini ; sinon la route est ouverte. |
| `u` (ou `url`) | Lien de la vidéo, encodé URL. |
| `mode` | Un des 5 modes (`keypoints` par défaut). |
| `wait` | Attente max en secondes (défaut `QUICK_WAIT`=25, plafonné à 90). Si le résumé n'est pas prêt, la route répond immédiatement et pousse le résultat dans Telegram (si `NOTIFY_TG_TOKEN`/`NOTIFY_TG_CHAT` sont définis). |

## Limites et sécurité

- Sans sous-titres, la transcription Whisper prend plusieurs minutes pour une
  vidéo longue et est limitée à `MAX_WHISPER_MINUTES`.
- YouTube peut bloquer les IP de datacenter : un `YT_PROXY` ou un fichier
  `cookies.txt` dans `./data/` peut être nécessaire.
- Exposez l'app derrière un reverse proxy TLS et définissez toujours `APP_TOKEN`
  si elle est accessible publiquement. Sans `APP_TOKEN` ni `QUICK_TOKEN`, la
  route `/q` est ouverte à tous et chaque appel déclenche des requêtes LLM payantes.
- `QUICK_TOKEN` donne accès au résumé par simple URL : gardez-le secret et
  révoquez-le en le changeant. **Attention** : le jeton passe en query string
  (`/q?t=…`) et peut donc apparaître dans les logs du reverse proxy et du serveur.
- Le service traite **un seul job à la fois** (Whisper occupe tout le CPU) ; les
  requêtes concurrentes attendent. L'état des jobs est **en mémoire** : il est
  perdu au redémarrage (l'historique SQLite, lui, persiste). La qualité des
  résumés dépend du LLM configuré.
- Le build n'épingle ni Deno (`latest` par défaut, surchargeable via le build-arg
  `DENO_VERSION`) ni yt-dlp (volontairement mis à jour au build pour suivre les
  changements de YouTube) : il n'est donc pas strictement reproductible.

### Confidentialité : ce que le service contacte

La clé API LLM ne quitte jamais le serveur. En revanche, contrairement à une
idée répandue, « auto-hébergé » ne veut pas dire « aucun appel sortant » :

- **L'API LLM configurée** (DeepSeek par défaut) reçoit la transcription ;
- **YouTube / les plateformes** (via youtube-transcript-api, yt-dlp et l'endpoint
  oEmbed pour le titre) reçoivent l'URL de la vidéo ;
- **Telegram** reçoit le résumé si `NOTIFY_TG_TOKEN`/`NOTIFY_TG_CHAT` sont définis ;
- **Le proxy éventuel** (`YT_PROXY`) voit le trafic d'extraction.

En revanche la PWA elle-même n'envoie rien à des tiers : les polices sont les
polices système (pas de Google Fonts), aucun tracker, aucune CDN.

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
```

Les tests couvrent les fonctions pures (`_norm_url`, `parse_subtitles`,
`detect_platform`, `_split`, contrôles de jetons) sans réseau ni modèle Whisper.
La CI (`.github/workflows/ci.yml`) lance `py_compile`, pytest et ruff.

## Licence

MIT — voir [LICENSE](LICENSE).
