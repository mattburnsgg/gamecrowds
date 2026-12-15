"""Shared test setup: the source tree on sys.path, a fresh data folder per test, the stand-in, the dummy
key, and a guard that refuses any network connection that is not to 127.0.0.1."""
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)
sys.path.insert(0, os.path.join(HERE, 'fixtures'))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import standin  # noqa: E402
import world  # noqa: E402

_real_create = socket.create_connection
_real_connect = socket.socket.connect


def _local_only(address):
    host = address[0] if isinstance(address, tuple) else address
    if host not in ('127.0.0.1', 'localhost', '::1'):
        raise AssertionError('test tried to reach the network: %r' % (address,))


def _guarded_create(address, *a, **k):
    _local_only(address)
    return _real_create(address, *a, **k)


def _guarded_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _local_only(address)
    return _real_connect(self, address)


socket.create_connection = _guarded_create
socket.socket.connect = _guarded_connect

ENV_KEYS = ('GAMECROWDS_STEAM_BASE', 'GAMECROWDS_YTAPI_BASE', 'GAMECROWDS_HOME', 'GAMECROWDS_YOUTUBE_API_KEY',
            'YOUTUBE_API_KEY', 'GAMECROWDS_DAILY_UNITS', 'GAMECROWDS_DAILY_SEARCHES', 'GAMECROWDS_IDF_PATH')


def sample_idf(folder):
    from gamecrowds.idf import build_idf
    output = Path(folder) / 'synthetic.tsv'
    build_idf(Path(HERE) / 'fixtures' / 'idf_corpus_synthetic.json', output)
    return str(output)


class StandinCase(unittest.TestCase):
    """Each test gets its own data folder and a running stand-in."""

    @classmethod
    def setUpClass(cls):
        cls.srv = standin.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        self.home = tempfile.mkdtemp(prefix='gamecrowds-test-')
        os.environ.update(standin.env_for(self.srv))
        os.environ['GAMECROWDS_HOME'] = self.home
        os.environ['GAMECROWDS_YOUTUBE_API_KEY'] = world.DUMMY_KEY
        os.environ['GAMECROWDS_IDF_PATH'] = sample_idf(self.home)
        self.srv.requests.clear()
        self.srv.youtube_keys.clear()
        self.srv.fail.clear()
        self.srv.fail_videos.clear()
        self.srv.cut_videos.clear()
        self.srv.videos_calls = 0
        self.srv.video_batches.clear()
        self.srv.fail_video_503_counts.clear()
        from gamecrowds.store import Store
        self.store = Store()

    def tearDown(self):
        self.store.close()
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.home, ignore_errors=True)

    def youtube_requests(self):
        return [(p, q) for p, q in self.srv.requests if p.startswith('/youtube/')]


def all_bytes(folder):
    """Every byte of every file under folder, joined (for leak checks)."""
    out = b''
    for root, _dirs, files in os.walk(folder):
        for f in files:
            with open(os.path.join(root, f), 'rb') as fh:
                out += fh.read()
    return out
