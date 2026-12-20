"""Tests sur les fonctions pures (aucun accès réseau, aucun modèle Whisper)."""
import pytest
from fastapi import HTTPException

from app.main import _norm_url, _require_quick_token, _require_token
from app.summarizer import _split
from app.transcriber import detect_platform, parse_subtitles


class _FakeRequest:
    def __init__(self, headers=None, query=None):
        self.headers = headers or {}
        self.query_params = query or {}


# --- _norm_url -------------------------------------------------------------

def test_norm_url_youtube_watch():
    assert _norm_url('https://www.youtube.com/watch?v=abc123XYZ_-&t=42&utm_source=x') == \
        'https://www.youtube.com/watch?v=abc123XYZ_-'


def test_norm_url_youtu_be():
    assert _norm_url('https://youtu.be/abc123XYZ_-?si=track') == \
        'https://www.youtube.com/watch?v=abc123XYZ_-'


def test_norm_url_shorts():
    assert _norm_url('https://www.youtube.com/shorts/abc123XYZ_-') == \
        'https://www.youtube.com/watch?v=abc123XYZ_-'


def test_norm_url_strips_tracking_params():
    out = _norm_url('https://www.tiktok.com/@user/video/123?is_from_webapp=1&utm_campaign=x&lang=fr')
    assert 'utm_campaign' not in out and 'lang=fr' in out


# --- detect_platform -------------------------------------------------------

@pytest.mark.parametrize('url,expected', [
    ('https://www.youtube.com/watch?v=x', 'YouTube'),
    ('https://youtu.be/x', 'YouTube'),
    ('https://www.tiktok.com/@u/video/1', 'TikTok'),
    ('https://www.instagram.com/reel/x/', 'Instagram'),
    ('https://fb.watch/x/', 'Facebook'),
    ('https://x.com/u/status/1', 'X'),
    ('https://www.twitch.tv/videos/1', 'Twitch'),
    ('https://example.com/x', None),
])
def test_detect_platform(url, expected):
    assert detect_platform(url) == expected


# --- parse_subtitles -------------------------------------------------------

def test_parse_subtitles_srt():
    raw = '1\n00:00:01,000 --> 00:00:02,000\nBonjour le monde\n\n2\n00:00:03,000 --> 00:00:04,000\n<i>deuxième</i> ligne\n'
    assert parse_subtitles(raw) == 'Bonjour le monde deuxième ligne'


def test_parse_subtitles_vtt_dedup_and_headers():
    raw = 'WEBVTT\nKind: captions\nLanguage: fr\n\n00:00:01.000 --> 00:00:02.000\nbonjour\n\n00:00:02.000 --> 00:00:03.000\nbonjour\n'
    assert parse_subtitles(raw) == 'bonjour'


# --- _split ----------------------------------------------------------------

def test_split_short_text_single_chunk():
    assert _split('texte court', 100) == ['texte court']


def test_split_respects_size_and_prefers_sentence():
    text = ' '.join(['phrase numéro %d.' % i for i in range(200)])
    chunks = _split(text, 500)
    assert len(chunks) > 1
    assert all(len(c) <= 500 for c in chunks)
    assert ' '.join(chunks).replace('  ', ' ') != ''


# --- authentification -------------------------------------------------------

import contextlib

from app.config import settings


@contextlib.contextmanager
def _tokens(app_token='', quick_token=''):
    # Settings est un dataclass frozen : on contourne avec object.__setattr__.
    old_app, old_quick = settings.app_token, settings.quick_token
    object.__setattr__(settings, 'app_token', app_token)
    object.__setattr__(settings, 'quick_token', quick_token)
    try:
        yield
    finally:
        object.__setattr__(settings, 'app_token', old_app)
        object.__setattr__(settings, 'quick_token', old_quick)


def test_require_token_open_when_no_app_token():
    with _tokens():
        _require_token(_FakeRequest())  # ne lève rien


def test_require_token_ok_and_ko():
    with _tokens(app_token='s3cret'):
        _require_token(_FakeRequest(headers={'x-app-token': 's3cret'}))
        with pytest.raises(HTTPException) as exc:
            _require_token(_FakeRequest(headers={'x-app-token': 'mauvais'}))
        assert exc.value.status_code == 401


def test_require_quick_token_accepts_quick_or_app():
    with _tokens(app_token='app-tok', quick_token='quick-tok'):
        _require_quick_token(_FakeRequest(query={'t': 'quick-tok'}))
        _require_quick_token(_FakeRequest(query={'t': 'app-tok'}))
        with pytest.raises(HTTPException):
            _require_quick_token(_FakeRequest(query={'t': 'nope'}))
        with pytest.raises(HTTPException):
            _require_quick_token(_FakeRequest(query={}))


def test_require_quick_token_open_when_no_tokens():
    with _tokens():
        _require_quick_token(_FakeRequest(query={}))  # ne lève rien
