import os
from dataclasses import dataclass


def _env(key, default=''):
    return (os.getenv(key) or default).strip()


def _int(key, default):
    try:
        return int(_env(key, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    deepseek_api_key: str = _env('DEEPSEEK_API_KEY')
    deepseek_base_url: str = _env('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
    deepseek_model: str = _env('DEEPSEEK_MODEL', 'deepseek-chat')
    whisper_model: str = _env('WHISPER_MODEL', 'base')
    whisper_threads: int = _int('WHISPER_THREADS', 2)
    max_whisper_minutes: int = _int('MAX_WHISPER_MINUTES', 90)
    max_transcript_chars: int = _int('MAX_TRANSCRIPT_CHARS', 30000)
    path_prefix: str = _env('PATH_PREFIX').rstrip('/')
    port: int = _int('PORT', 8080)
    db_path: str = _env('DB_PATH', '/data/app.db')
    cookies_path: str = _env('COOKIES_PATH', '/data/cookies.txt')
    app_token: str = _env('APP_TOKEN')
    # Proxy résidentiel, appliqué à YouTube uniquement. Ex. http://user:pass@host:port
    # {session} (optionnel) est remplacé par un id aléatoire à chaque vidéo.
    yt_proxy: str = _env('YT_PROXY')
    # true = faire passer aussi les autres plateformes par le proxy
    yt_proxy_all: bool = _env('YT_PROXY_ALL').lower() in ('1', 'true', 'yes', 'on')

    # Route GET /q pour un clavier / Raccourci iOS : jeton en query, dédié et révocable seul.
    quick_token: str = _env('QUICK_TOKEN')
    # Attente maximale côté clavier (secondes) avant de basculer en notification Telegram.
    quick_wait: int = max(0, _int('QUICK_WAIT', 25))
    # Notification Telegram du résumé terminé après le départ du clavier.
    notify_tg_token: str = _env('NOTIFY_TG_TOKEN')
    notify_tg_chat: str = _env('NOTIFY_TG_CHAT')


settings = Settings()

# « change-me » est la valeur d'exemple historique : la refuser évite une app
# « protégée » par un code public en cas de copie tel quel du .env.example.
if settings.app_token == 'change-me' or settings.quick_token == 'change-me':
    raise RuntimeError(
        'APP_TOKEN/QUICK_TOKEN vaut « change-me » : choisissez un code réel ou laissez vide.')
