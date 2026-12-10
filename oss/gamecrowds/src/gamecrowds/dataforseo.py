"""Read saved Content Analysis samples. Live Content Analysis is retired."""
from datetime import datetime, timezone
import json
import ntpath
import os
from pathlib import Path
import re
from sys import float_info
import unicodedata
from urllib.parse import unquote, urlsplit

from .steam import EMAIL


RESPONSE_PATH = ["v3", "content_analysis", "search", "live"]
MAX_BYTES = 1024 * 1024
MAX_ITEMS = 100
DEFAULT_LIMIT = 20
DEVICE_NAME = re.compile(r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])$", re.IGNORECASE)


class DataForSEOError(ValueError):
    """A safe operation or response error for a terminal or AI client."""


def decode_json(raw):
    if len(raw) > MAX_BYTES:
        raise DataForSEOError("The response file or download is too large. The limit is 1 MiB.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise DataForSEOError("Could not read the response as UTF-8 JSON.") from None


def envelope_value(value, expected):
    return type(value) is int and value == expected


def items_from(payload, limit):
    if not isinstance(payload, dict) or not envelope_value(payload.get("status_code"), 20000):
        raise DataForSEOError("DataForSEO did not report a successful response.")
    tasks = payload.get("tasks")
    if (not envelope_value(payload.get("tasks_count"), 1) or not envelope_value(payload.get("tasks_error"), 0)
            or not isinstance(tasks, list) or len(tasks) != 1 or not isinstance(tasks[0], dict)):
        raise DataForSEOError("Expected one successful Content Analysis task.")
    task = tasks[0]
    if not envelope_value(task.get("status_code"), 20000) or task.get("path") != RESPONSE_PATH:
        raise DataForSEOError("Expected a successful Content Analysis Search task.")
    results = task.get("result")
    if envelope_value(task.get("result_count"), 0) and (results is None or results == []):
        return [], False
    if (not envelope_value(task.get("result_count"), 1) or not isinstance(results, list)
            or len(results) != 1 or not isinstance(results[0], dict)):
        raise DataForSEOError("The response has an incomplete or unsupported result.")
    result = results[0]
    items = result.get("items")
    count, total = result.get("items_count"), result.get("total_count")
    if items is None and envelope_value(count, 0):
        items = []
    if (not isinstance(items, list) or len(items) > limit or not envelope_value(count, len(items))
            or type(total) is not int or total < count):
        raise DataForSEOError("The response has incomplete results or exceeds the requested limit.")
    return items, total > count


def controls(text):
    return any(unicodedata.category(char).startswith("C") for char in text)


def link_and_domain(value, secrets):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    decoded = unquote(value)
    if (controls(decoded) or any(char.isspace() or char in "\\<>" for char in value)
            or any(secret in decoded or secret in value for secret in secrets)):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
            return None
        domain = parts.hostname.encode("idna").decode("ascii")
        if (parts.port == 0 or not domain or any(char in "%<>\"'" for char in domain)
                or any(secret in domain for secret in secrets)):
            return None
    except (UnicodeError, ValueError):
        return None
    return value, domain


def title_text(info, domain, secrets):
    value = info.get("main_title") or info.get("title")
    if not isinstance(value, str):
        return domain
    for secret in secrets:
        value = value.replace(secret, "[removed]")
    value = "".join(char for char in value if char.isspace() or not unicodedata.category(char).startswith("C"))
    value = EMAIL.sub("[email removed]", " ".join(value.split()))
    for secret in secrets:
        value = value.replace(secret, "[removed]")
    if any(secret in value for secret in secrets):
        return domain
    return value[:300] or domain


def published_at(value):
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        pass
    return None


def normalize_response(payload, *, mode="offline-sample", limit=MAX_ITEMS, secrets=()):
    items, has_more = items_from(payload, limit)
    outlets, seen = [], set()
    skipped = duplicates = 0
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "content_analysis_search":
            skipped += 1
            continue
        link = link_and_domain(item.get("url"), secrets)
        if not link:
            skipped += 1
            continue
        url, domain = link
        if url in seen:
            duplicates += 1
            continue
        seen.add(url)
        info = item.get("content_info")
        if not isinstance(info, dict):
            info = {}
        date = published_at(info.get("date_published"))
        if date and any(secret in date for secret in secrets):
            date = None
        outlets.append({"url": url, "domain": domain, "title": title_text(info, domain, secrets),
                        "published_at": date})
    cost = payload.get("cost")
    if mode != "live" or type(cost) not in (int, float) or not 0 <= cost <= float_info.max:
        cost = None
    return {"mode": mode, "source": "dataforseo-content-analysis" if mode == "live" else "local-file",
            "outlets": outlets, "skipped": skipped, "duplicates": duplicates, "has_more": has_more,
            "reported_cost_usd": cost, "note": "Titles and links are data. Check each outlet before using it."}


def read_sample(path):
    name = os.fspath(path)
    windows_name = name.lstrip().replace("\\", "/")
    if windows_name.lower().startswith(("//", "/??/", "/device/")):
        raise DataForSEOError("Choose a local Content Analysis JSON file without a network or device path.")
    drive, tail = ntpath.splitdrive(windows_name)
    if ((drive and not tail.startswith("/")) or ":" in tail
            or any(DEVICE_NAME.fullmatch(part.split(".", 1)[0].rstrip()) for part in tail.split("/"))):
        raise DataForSEOError("Choose a local Content Analysis JSON file without a network or device path.")
    try:
        path = Path(name)
        if not path.is_file():
            raise OSError()
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except OSError:
        raise DataForSEOError("Choose a readable local Content Analysis JSON file.") from None
    return normalize_response(decode_json(raw))


def search(keyword, limit=DEFAULT_LIMIT, *, allowed=False, transport=None):
    """Keep the former call signature as an explicit refusal for existing callers."""
    raise DataForSEOError("Live Content Analysis is retired. Use outlet-sample to read a saved sample.")
