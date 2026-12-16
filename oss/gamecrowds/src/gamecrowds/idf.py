"""Read local scoring weights or compile them from a developer's own corpus."""
import errno
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import tempfile
import unicodedata

from . import config

MAX_TSV = 4 * 1024 * 1024
MAX_JSON = 16 * 1024 * 1024
MAX_DOCUMENTS = 50_000
MAX_TAGS = 10_000
MAX_DOCUMENT_TAGS = 256
MAX_ENTRIES = 1_000_000
MAX_TAG_ID = 2**32 - 1
WEIGHT_TOLERANCE = 0.00000051
COLUMNS = 'tagid\ttag\tdf\tidf'
HEADER = re.compile(r'# library size N=([1-9][0-9]{0,4}) games; idf = ln\(N / df\); unseen tag idf = ln\(N\) = ([0-9]{1,2}\.[0-9]{6})')
REQUIRED = ('Set GAMECROWDS_IDF_PATH to a valid local tag weight TSV for automatic scoring. '
            'Create one with gamecrowds idf-build CORPUS_JSON OUTPUT_TSV. '
            'For leads without scoring, give a comp list or use the full game ID for an existing saved comp set.')


EQUAL_NOTE = ('Scored with equal tag weights: every shared Steam tag counts the same. For weighted scoring, build a '
              'tag weight table with gamecrowds idf-build and set GAMECROWDS_IDF_PATH to it.')
CUSTOM_NOTE = 'Scored with your tag weight table from GAMECROWDS_IDF_PATH.'


class IDFError(ValueError):
    """A local scoring input cannot be used."""


def load_scoring():
    """Return (weights, unseen-tag weight, custom) for comp scoring.

    With GAMECROWDS_IDF_PATH unset, every tag gets the same weight (1.0), so comps are scored by shared Steam
    tags out of the box. When the variable is set, the table must be valid: a configured but unusable table
    is an error, never a silent fallback."""
    if not config.idf_path():
        return {}, 1.0, False
    weights, maximum = load_idf()
    return weights, maximum, True


def windows_drive_type(anchor):
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(anchor))


def _validate_windows_drive(anchor):
    if windows_drive_type(anchor) not in (2, 3, 5, 6):
        raise IDFError('Keep tag weight files on a local drive.')


def _reserved(windows):
    check = getattr(os.path, 'isreserved', None)
    if check is not None:
        return any(check(part) for part in windows.parts if part != windows.anchor)
    return os.name == 'nt' and any(PureWindowsPath(part).is_reserved() for part in windows.parts
                                   if part != windows.anchor)


def local_path(value):
    raw = os.fspath(value)
    # Validate syntax before any lstat, including on an explicitly mapped remote drive.
    windows = PureWindowsPath(raw)
    initial_drive = re.match(r'^[a-zA-Z]:[/\\]', raw)
    tail = raw[2:] if initial_drive else raw
    if (not raw or raw.startswith(('\\', '//')) or ':' in tail or '\x00' in raw
            or '..' in windows.parts or _reserved(windows) or (windows.drive and not initial_drive)):
        raise IDFError('Use a local file path with no parent traversal, device path or URL.')
    if os.name != 'nt' and initial_drive:
        raise IDFError('Use a local file path for this operating system.')
    path = Path(raw).absolute()
    if os.name == 'nt':
        _validate_windows_drive(path.anchor)
    return path


def is_macos_system_link(path):
    """Return True only for macOS root /var -> private/var and /tmp -> private/tmp OS symlinks."""
    if sys.platform != 'darwin':
        return False
    raw = path.as_posix()
    try:
        if raw == '/var':
            return os.readlink(raw) == 'private/var'
        if raw == '/tmp':
            return os.readlink(raw) == 'private/tmp'
    except OSError:
        return False
    return False


def _regular(path, *, new=False):
    for component in reversed(path.parents):
        info = component.lstat()
        if _linked(info):
            if is_macos_system_link(component) and stat.S_ISDIR(component.stat().st_mode):
                continue
            raise IDFError('Use an existing local folder, without symlinks or shortcuts in its path.')
        if not stat.S_ISDIR(info.st_mode):
            raise IDFError('Use an existing local folder, without symlinks or shortcuts in its path.')
    try:
        info = path.lstat()
    except FileNotFoundError:
        if new:
            return None
        raise
    if _linked(info) or not stat.S_ISREG(info.st_mode):
        raise IDFError('Use a regular local file, without symlinks or shortcuts in its path.')
    return info


def _linked(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool((getattr(info, 'st_file_attributes', 0) or 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _bounded_text(path, maximum):
    info = _regular(path)
    if info.st_size > maximum:
        raise IDFError('The local file exceeds the supported size.')
    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or not stat.S_ISREG(opened.st_mode):
            raise IDFError('The local input changed while opening it.')
        bits = stream.read(maximum + 1)
    if len(bits) > maximum:
        raise IDFError('The local file exceeds the supported size.')
    return bits.decode('utf-8')


def _positive(text, maximum):
    if not re.fullmatch(r'[1-9][0-9]{0,9}', text) or int(text) > maximum:
        raise IDFError('The tag weight file contains an invalid whole number.')
    return int(text)


def _weight(text, expected):
    if not re.fullmatch(r'[0-9]{1,2}\.[0-9]{6}', text):
        raise IDFError('The tag weight file contains an invalid weight.')
    value = float(text)
    if not math.isfinite(value) or abs(value - expected) > WEIGHT_TOLERANCE:
        raise IDFError('The tag weight file has a weight that doesn\'t match its game counts.')
    return value


def load_idf(path=None):
    """Return the validated table and the historic unseen-tag weight ln(N)."""
    try:
        path = local_path(path if path is not None else config.idf_path())
        lines = _bounded_text(path, MAX_TSV).splitlines()
        header = HEADER.fullmatch(lines[0]) if lines else None
        if not header or not 3 <= len(lines) <= MAX_TAGS + 2 or lines[1] != COLUMNS:
            raise IDFError('The tag weight file has invalid headers or the wrong number of rows.')
        n = _positive(header[1], MAX_DOCUMENTS)
        maximum = math.log(n)
        _weight(header[2], maximum)
        weights = {}
        for line in lines[2:]:
            fields = line.split('\t')
            if len(fields) != 4 or not fields[1].strip():
                raise IDFError('The tag weight file has an invalid row.')
            tag = _positive(fields[0], MAX_TAG_ID)
            count = _positive(fields[2], n)
            if tag in weights:
                raise IDFError('The tag weight file lists the same tag ID twice.')
            weights[tag] = _weight(fields[3], math.log(n / count))
        return weights, maximum
    except IDFError as error:
        raise IDFError(f'{error} {REQUIRED}') from None
    except (OSError, UnicodeError):
        raise IDFError(REQUIRED) from None


def _json_object(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise IDFError('The corpus has a duplicate JSON field.')
    return result


def _frequencies(source):
    try:
        raw = json.loads(_bounded_text(source, MAX_JSON), object_pairs_hook=_json_object)
    except (UnicodeError, ValueError, RecursionError):
        raise IDFError('Expected a valid UTF-8 JSON corpus.') from None
    if not isinstance(raw, dict) or raw.keys() != {'documents'}:
        raise IDFError('The corpus must contain a documents array.')
    docs = raw['documents']
    if not isinstance(docs, list) or not 1 <= len(docs) <= MAX_DOCUMENTS:
        raise IDFError(f'The corpus must contain 1 to {MAX_DOCUMENTS} documents.')
    ids, counts, submitted = set(), {}, 0
    for doc in docs:
        if not isinstance(doc, dict) or doc.keys() != {'id', 'tag_ids'}:
            raise IDFError('Every document must contain an id and tag_ids.')
        identity, tags = doc['id'], doc['tag_ids']
        if (not isinstance(identity, str) or not identity.strip()
                or any(unicodedata.category(c) in {'Cc', 'Cs'} for c in identity)
                or len(identity.encode('utf-8')) > 128 or identity in ids):
            raise IDFError('Document IDs must be unique, nonempty and at most 128 UTF-8 bytes, without control characters.')
        if (not isinstance(tags, list) or not 1 <= len(tags) <= MAX_DOCUMENT_TAGS
                or any(type(tag) is not int or not 1 <= tag <= MAX_TAG_ID for tag in tags)):
            raise IDFError('Each document needs 1 to 256 positive unsigned 32-bit tag IDs.')
        ids.add(identity)
        submitted += len(tags)
        for tag in set(tags):
            counts[tag] = counts.get(tag, 0) + 1
        if submitted > MAX_ENTRIES or len(counts) > MAX_TAGS:
            raise IDFError('The corpus exceeds the total tag entry or distinct tag limit.')
    return len(docs), counts


_LINK_FALLBACK_ERRNOS = frozenset(
    code for code in (
        errno.EXDEV, errno.EPERM, getattr(errno, 'ENOTSUP', None), getattr(errno, 'EOPNOTSUPP', None)
    )
    if code is not None
)


def publish_new(temp, target, *, exists_error, fallback_error):
    """Publish temp to non-existing target via hard link, falling back to atomic os.replace on ExFAT/cross-device."""
    if _regular(target, new=True) is not None:
        raise exists_error
    try:
        os.link(temp, target)
    except FileExistsError:
        raise exists_error from None
    except OSError as exc:
        if exc.errno not in _LINK_FALLBACK_ERRNOS and getattr(exc, 'winerror', None) not in (1, 50):
            raise fallback_error from None
        if _regular(target, new=True) is not None:
            raise exists_error from None
        os.replace(temp, target)


def build_idf(corpus, output):
    """Compile once, then publish the generated TSV without replacing an existing name."""
    try:
        source, target = local_path(corpus), local_path(output)
        source_info = _regular(source)
        target_info = _regular(target, new=True)
        if target_info is not None:
            if os.path.samestat(source_info, target_info):
                raise IDFError('The corpus and output must be different files.')
            raise IDFError('The output file already exists.')
        n, counts = _frequencies(source)
        stream = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', prefix='.idf-',
                                             dir=target.parent, delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(f'# library size N={n} games; idf = ln(N / df); unseen tag idf = ln(N) = {math.log(n):.6f}\n')
                stream.write(COLUMNS + '\n')
                for tag, df in sorted(counts.items()):
                    stream.write(f'{tag}\ttag-{tag}\t{df}\t{math.log(n / df):.6f}\n')
            publish_new(
                temp,
                target,
                exists_error=IDFError('The output file already exists.'),
                fallback_error=IDFError('Could not publish the output. Choose a local directory that supports hard links.'),
            )
        finally:
            temp.unlink(missing_ok=True)
    except OSError:
        raise IDFError('Couldn\'t read your games file or write the tag weight file.') from None
    return n, len(counts)
