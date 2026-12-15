"""Bounded, fixed-route HTTP for free dossier provider reads."""
import http.client
import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

from . import config


MAX_RESPONSE = 1_048_576
MAX_REQUEST = 8192
TIMEOUT = 10
ROUTES = {
    "youtube.search": ("GET", "https://www.googleapis.com/youtube/v3/search"),
    "youtube.videos": ("GET", "https://www.googleapis.com/youtube/v3/videos"),
    "twitch.token": ("POST", "https://id.twitch.tv/oauth2/token"),
    "twitch.videos": ("GET", "https://api.twitch.tv/helix/videos"),
    "twitch.user_videos": ("GET", "https://api.twitch.tv/helix/videos"),
    "twitch.clips": ("GET", "https://api.twitch.tv/helix/clips"),
    "twitch.users": ("GET", "https://api.twitch.tv/helix/users"),
    "igdb.sources": ("POST", "https://api.igdb.com/v4/external_game_sources"),
    "igdb.external": ("POST", "https://api.igdb.com/v4/external_games"),
    "igdb.games": ("POST", "https://api.igdb.com/v4/games"),
}


class SourceError(ValueError):
    """A provider request did not yield a safe complete response."""


class _NoRedirect(config.NoRedirect):
    pass


def _send(request, timeout):
    opener = config.http_opener(_NoRedirect)
    with opener.open(request, timeout=timeout) as response:
        return response.read(MAX_RESPONSE + 1)


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError()
    return record


def _constant(_):
    raise ValueError()


def request(route, *, query=None, headers=None, form=None, text=None, send=None):
    if route not in ROUTES:
        raise SourceError("Unsupported dossier provider route.")
    method, base = ROUTES[route]
    if (form is not None and text is not None) or (method == "GET" and (form is not None or text is not None)):
        raise SourceError("Unsupported dossier request shape.")
    url = base + ("?" + urlencode(query, doseq=True) if query else "")
    data = None
    fields = {"Accept": "application/json", **(headers or {})}
    if form is not None:
        fields["Content-Type"] = "application/x-www-form-urlencoded"
        data = urlencode(form).encode("ascii")
    elif text is not None:
        fields["Content-Type"] = "; ".join(("text/plain", "charset=utf-8"))
        data = text.encode("utf-8")
    if len(url.encode("ascii")) + len(data or b"") > MAX_REQUEST:
        raise SourceError("Dossier request exceeds the supported limit.")
    try:
        raw = (send or _send)(Request(url, data, fields, method=method), TIMEOUT)
        if type(raw) is not bytes or len(raw) > MAX_RESPONSE:
            raise ValueError()
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant)
    except HTTPError as error:
        config.close_http_error(error)
        if 300 <= error.code < 400:
            raise SourceError("Dossier provider redirected the request.") from None
        if error.code == 429:
            raise SourceError("Dossier provider limited the request.") from None
        raise SourceError("Dossier provider rejected the request.") from None
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise SourceError("Dossier provider response was incomplete or invalid.") from None
