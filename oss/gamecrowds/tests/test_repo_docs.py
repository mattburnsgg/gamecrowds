"""The repository docs: every relative link and image in README.md and CONTRIBUTING.md points at a file that ships,
in-page anchors match a heading, README images stay small and registered, and the reader-facing docs keep the
no-semicolon, no-em-dash rule. Runs the same in the source tree and in a staged candidate."""
from pathlib import Path, PurePosixPath
import re
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1]
RELEASE = runpy.run_path(str(ROOT / 'tools' / 'release.py'))
FILES = set(RELEASE['FILES'])
SHIPPED_DIRECTORIES = {parent.as_posix() for name in FILES for parent in PurePosixPath(name).parents
                       if parent != PurePosixPath('.')}
LINKED_DOCS = ('README.md', 'CONTRIBUTING.md')
PLAIN_DOCS = ('README.md', 'CONTRIBUTING.md', 'SECURITY.md', 'BENCHMARK.md', 'THIRD-PARTY-NOTICES.md')
ASSETS = 'docs/assets'
MAX_ASSET_BYTES = 150 * 1024
MAGIC = {'.png': (b'\x89PNG\r\n\x1a\n',), '.webp': (b'RIFF',), '.jpg': (b'\xff\xd8\xff',)}

FENCE = re.compile(r'^```.*?^```', re.DOTALL | re.MULTILINE)
INLINE_CODE = re.compile(r'`[^`\n]*`')
MARKDOWN_LINK = re.compile(r'!?\[[^\]\n]*\]\(([^)\s]+)\)')
HTML_LINK = re.compile(r'\b(?:href|src)="([^"]+)"')
HEADING = re.compile(r'^#{1,6}\s+(.+?)\s*$', re.MULTILINE)


def prose(text):
    """The text with fenced code and inline code removed, so sample commands are not read as links."""
    return INLINE_CODE.sub('', FENCE.sub('', text))


def links(text):
    body = prose(text)
    return MARKDOWN_LINK.findall(body) + HTML_LINK.findall(body)


def slug(heading):
    """GitHub's heading anchor: lower case, punctuation dropped except hyphens, spaces to hyphens."""
    return re.sub(r'[^\w\- ]', '', heading.strip().lower()).replace(' ', '-')


def anchors(text):
    return {slug(match) for match in HEADING.findall(FENCE.sub('', text))}


def read(name):
    return (ROOT / name).read_text(encoding='utf-8')


class RelativeLinks(unittest.TestCase):
    def test_every_relative_link_and_image_ships(self):
        for name in LINKED_DOCS:
            base = PurePosixPath(name).parent
            for target in links(read(name)):
                if re.match(r'^[a-z][a-z0-9+.-]*:', target, re.IGNORECASE) or target.startswith('#'):
                    continue
                path = target.split('#', 1)[0]
                with self.subTest(doc=name, target=target):
                    resolved = PurePosixPath(*(base / path).parts)
                    self.assertNotIn('..', resolved.parts, 'links must stay inside the package')
                    shipped = resolved.as_posix() in FILES or resolved.as_posix().rstrip('/') in SHIPPED_DIRECTORIES
                    self.assertTrue(shipped, 'not on the release allowlist')
                    self.assertTrue((ROOT / resolved).exists(), 'missing on disk')

    def test_in_page_anchors_match_a_heading(self):
        for name in LINKED_DOCS:
            text = read(name)
            known = anchors(text)
            for target in links(text):
                if target.startswith('#'):
                    with self.subTest(doc=name, target=target):
                        self.assertIn(target[1:], known)

    def test_links_into_other_docs_match_their_headings(self):
        for name in LINKED_DOCS:
            for target in links(read(name)):
                path, _, fragment = target.partition('#')
                if fragment and path.endswith('.md') and not re.match(r'^[a-z]+:', path):
                    with self.subTest(doc=name, target=target):
                        self.assertIn(fragment, anchors(read(path)))


class Assets(unittest.TestCase):
    def assets(self):
        folder = ROOT / ASSETS
        return sorted(path for path in folder.iterdir() if path.is_file())

    def test_assets_exist_and_are_registered(self):
        found = self.assets()
        self.assertTrue(found, 'docs/assets holds the README images')
        registered = {name for name in FILES if name.startswith(ASSETS + '/')}
        self.assertEqual({'%s/%s' % (ASSETS, path.name) for path in found}, registered)
        contents = read('PACKAGE-CONTENTS.md')
        for path in found:
            with self.subTest(asset=path.name):
                self.assertIn(path.name, contents, 'describe the asset in PACKAGE-CONTENTS.md')

    def test_assets_are_small_real_images(self):
        for path in self.assets():
            with self.subTest(asset=path.name):
                data = path.read_bytes()
                self.assertLessEqual(len(data), MAX_ASSET_BYTES)
                self.assertIn(path.suffix, MAGIC)
                self.assertTrue(data.startswith(MAGIC[path.suffix]), 'file contents do not match the extension')
                if path.suffix == '.webp':
                    self.assertEqual(data[8:12], b'WEBP')

    def test_readme_shows_every_asset(self):
        text = read('README.md')
        for path in self.assets():
            with self.subTest(asset=path.name):
                self.assertIn('%s/%s' % (ASSETS, path.name), text)

    def test_artwork_rights_are_stated(self):
        notice = read('NOTICE')
        self.assertIn('Glim mascot artwork and custom diagrams under docs/assets/ are copyright Matt Burns, '
                      'all rights reserved.', notice)
        third_party = read('THIRD-PARTY-NOTICES.md')
        self.assertIn('MIT License', third_party)
        for name in ('cli-comps.png', 'cli-version-status.png'):
            self.assertIn(name, third_party)


class ManifestParity(unittest.TestCase):
    def test_source_manifest_includes_exactly_the_allowlist(self):
        # setuptools adds the package under src/ itself, so MANIFEST.in lists every other allowlisted file.
        lines = read('MANIFEST.in').splitlines()
        included = {line.split(' ', 1)[1] for line in lines if line.startswith('include ')}
        self.assertEqual(included, {name for name in FILES if not name.startswith('src/')})

        candidates = [ROOT / '.github' / 'workflows']
        if len(ROOT.parents) > 1:
            candidates.append(ROOT.parents[1] / '.github' / 'workflows')
        workflow_dirs = [path for path in candidates if path.is_dir()]
        self.assertTrue(list((ROOT / '.github' / 'workflows').glob('*.yml')))
        try:
            import yaml
        except ImportError:
            yaml = None
        for wf_dir in workflow_dirs:
            for wf in sorted(wf_dir.glob('*.yml')):
                text = wf.read_text(encoding='utf-8')
                with self.subTest(workflow=str(wf)):
                    if yaml is not None:
                        self.assertIsInstance(yaml.safe_load(text), dict)
                    for lineno, line in enumerate(text.splitlines(), 1):
                        stripped = line.lstrip()
                        if stripped.startswith('run:'):
                            value = stripped[4:].strip()
                            if not value.startswith(('|', '>', "'", '"')):
                                self.assertNotIn(': ', value, f'{wf.name}:{lineno} unquoted run scalar contains ": "')


class PlainDocs(unittest.TestCase):
    def test_reader_facing_docs_skip_semicolons_and_em_dashes(self):
        for name in PLAIN_DOCS:
            with self.subTest(doc=name):
                text = read(name)
                self.assertNotIn(';', text)
                self.assertNotIn('—', text)

    def test_readme_names_the_offline_test_command(self):
        command = 'python -I -B -m unittest discover -s tests -v'
        self.assertIn(command, read('README.md'))
        self.assertIn(command, read('CONTRIBUTING.md'))


if __name__ == '__main__':
    unittest.main()
