import logging
import threading

from openai import APIError, APIStatusError, APITimeoutError, AuthenticationError, OpenAI, RateLimitError

from .config import settings
from .modes import MODES

log = logging.getLogger('vidsum.summarizer')

SUMMARY_MAX_TOKENS = 1500
TRANSLATE_MAX_TOKENS = 4000
TRANSLATE_CHUNK_CHARS = 6000


class SummarizeError(Exception):
    pass


_client = None
_lock = threading.Lock()


def _get_client():
    global _client
    if not settings.deepseek_api_key:
        raise SummarizeError('Clé DEEPSEEK_API_KEY absente côté serveur.')
    if _client is None:
        with _lock:
            if _client is None:
                _client = OpenAI(api_key=settings.deepseek_api_key, base_url=settings.deepseek_base_url,
                                 timeout=180, max_retries=2)
    return _client


def _chat(system, user, max_tokens):
    try:
        resp = _get_client().chat.completions.create(
            model=settings.deepseek_model,
            messages=[{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            temperature=0.3,
            max_tokens=max_tokens,
        )
    except AuthenticationError:
        raise SummarizeError('Clé DeepSeek refusée : vérifiez DEEPSEEK_API_KEY.')
    except RateLimitError:
        raise SummarizeError('DeepSeek limite temporairement les requêtes. Réessayez dans un instant.')
    except APITimeoutError:
        raise SummarizeError('DeepSeek n’a pas répondu à temps. Réessayez.')
    except APIStatusError as e:
        if e.status_code == 402:
            raise SummarizeError('Solde DeepSeek insuffisant : rechargez le compte.')
        log.warning('DeepSeek HTTP %s: %s', e.status_code, e)
        raise SummarizeError(f'Erreur DeepSeek (HTTP {e.status_code}).')
    except APIError as e:
        log.warning('DeepSeek error: %s', e)
        raise SummarizeError('Impossible de joindre DeepSeek.')
    text = (resp.choices[0].message.content or '').strip()
    if not text:
        raise SummarizeError('DeepSeek a renvoyé une réponse vide.')
    return text


def _split(text, size):
    chunks = []
    while len(text) > size:
        cut = text.rfind('. ', 0, size)
        if cut < size // 2:
            cut = text.rfind(' ', 0, size)
        if cut <= 0:
            cut = size - 1
        chunks.append(text[:cut + 1].strip())
        text = text[cut + 1:]
    if text.strip():
        chunks.append(text.strip())
    return chunks


def summarize(transcript, mode_id, title):
    mode = MODES[mode_id]
    limit = settings.max_transcript_chars
    truncated = len(transcript) > limit
    text = transcript[:limit]
    if mode_id == 'translate':
        parts = [
            _chat(mode['system'], mode['prompt'].format(title=title, transcript=chunk), TRANSLATE_MAX_TOKENS)
            for chunk in _split(text, TRANSLATE_CHUNK_CHARS)
        ]
        result = '\n\n'.join(parts)
    else:
        result = _chat(mode['system'], mode['prompt'].format(title=title, transcript=text), SUMMARY_MAX_TOKENS)
    if truncated:
        result += f'\n\n*Transcription longue : seuls les {limit} premiers caractères ont été traités.*'
    return result
