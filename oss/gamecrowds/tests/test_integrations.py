"""The Claude Code plugin and the Claude Desktop .mcpb bundle: manifests, version parity with pyproject.toml,
exact tool parity with the MCP server, no stored secrets, and a deterministic, self-checking bundle build.
Offline: the bundle smoke test starts the bundled server for initialize, tools/list and quota_status only."""
import copy
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

import helpers  # noqa: F401  (puts the source tree on sys.path)
import gamecrowds
from gamecrowds import mcp_server

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / 'integrations' / 'claude-code'
DESKTOP = ROOT / 'integrations' / 'claude-desktop'
BUILD = runpy.run_path(str(ROOT / 'tools' / 'build_mcpb.py'))
DESKTOP_MAIN = runpy.run_path(str(ROOT / 'integrations' / 'claude-desktop' / 'server' / 'main.py'), run_name='desktop_main')
RELEASE = runpy.run_path(str(ROOT / 'tools' / 'release.py'))
BundleError = BUILD['BundleError']
SECRET_ENV = ('GAMECROWDS_YOUTUBE_API_KEY', 'GAMECROWDS_DOSSIER_TWITCH_CLIENT_ID', 'GAMECROWDS_DOSSIER_TWITCH_CLIENT_SECRET')
# Switches the plugin passes through so live dossier scans work when the user turns them on in their shell.
LIVE_SWITCHES = ('GAMECROWDS_ENABLE_DOSSIER_LIVE', 'GAMECROWDS_DOSSIER_YOUTUBE', 'GAMECROWDS_DOSSIER_TWITCH',
                 'GAMECROWDS_DOSSIER_IGDB_NONCOMMERCIAL')
SERVER_TOOLS = [tool['name'] for tool in mcp_server.TOOLS + mcp_server._DOSSIER_TOOLS]
INTEGRATION_FILES = (
    'integrations/claude-code/.claude-plugin/marketplace.json',
    'integrations/claude-code/.claude-plugin/plugin.json',
    'integrations/claude-code/.mcp.json',
    'integrations/claude-code/README.md',
    'integrations/claude-code/skills/find-indie-creators/SKILL.md',
    'integrations/claude-desktop/README.md',
    'integrations/claude-desktop/manifest.json',
    'integrations/claude-desktop/server/main.py',
    'tests/test_integrations.py',
    'tools/build_mcpb.py',
)
# Shapes of real credentials: Google API keys, long hex or base64 runs, and bearer tokens.
SECRET_SHAPES = re.compile(r'AIza[0-9A-Za-z_-]{20,}|\b[0-9a-f]{32,}\b|\b[A-Za-z0-9+/]{40,}={0,2}|Bearer\s+\S+')


def load(path):
    with open(path, encoding='utf-8') as stream:
        return json.load(stream)


def version():
    return BUILD['project_version']()


class ClaudeCodePlugin(unittest.TestCase):
    def test_plugin_manifest_matches_the_package(self):
        plugin = load(CODE / '.claude-plugin' / 'plugin.json')
        self.assertEqual(plugin['name'], 'gamecrowds')
        self.assertEqual(plugin['version'], version())
        self.assertEqual(plugin['version'], gamecrowds.__version__)
        self.assertEqual(plugin['license'], 'AGPL-3.0-or-later')
        self.assertEqual(plugin['homepage'], 'https://github.com/mattburnsgg/gamecrowds')
        self.assertEqual(plugin['repository'], 'https://github.com/mattburnsgg/gamecrowds')
        self.assertTrue(plugin['author']['name'])
        self.assertTrue(plugin['description'])

    def test_marketplace_serves_this_folder(self):
        market = load(CODE / '.claude-plugin' / 'marketplace.json')
        self.assertEqual(market['name'], 'gamecrowds')
        self.assertTrue(market['owner']['name'])
        self.assertEqual([(entry['name'], entry['source']) for entry in market['plugins']], [('gamecrowds', './')])

    def test_mcp_server_reads_keys_from_the_environment_only(self):
        servers = load(CODE / '.mcp.json')['mcpServers']
        self.assertEqual(list(servers), ['gamecrowds'])
        server = servers['gamecrowds']
        self.assertEqual((server['command'], server['args']), ('gamecrowds', ['mcp']))
        self.assertEqual(sorted(server['env']), sorted(SECRET_ENV + LIVE_SWITCHES))
        for name, value in server['env'].items():
            # ${NAME:-} expands to the user's own variable, or to nothing so the keyless tools still start.
            self.assertEqual(value, '${%s:-}' % name)

    def test_skill_names_real_tools_and_keeps_decisions_with_the_developer(self):
        path = CODE / 'skills' / 'find-indie-creators' / 'SKILL.md'
        text = path.read_text(encoding='utf-8')
        front = re.match(r'^---\n(.*?)\n---\n', text, re.DOTALL)
        self.assertIsNotNone(front, 'SKILL.md needs YAML frontmatter')
        fields = dict(line.split(': ', 1) for line in front.group(1).splitlines())
        self.assertEqual(fields['name'], path.parent.name)
        self.assertGreater(len(fields['description']), 40)
        workflow = ('quota_status', 'dossier_doctor', 'find_comps', 'comp_reviews', 'find_leads', 'dossier_scan',
                    'dossier_dedupe', 'dossier_export', 'export_csv', 'track_coverage', 'list_coverage')
        for tool in workflow:
            self.assertIn(tool, SERVER_TOOLS)
            self.assertIn('`%s`' % tool, text)
        mentioned = set(re.findall(r'`((?:find|track|list|export|comp|quota|refresh|dossier)_[a-z_]+)`', text))
        self.assertLessEqual(mentioned, set(SERVER_TOOLS))
        for command in ('gamecrowds confirm', 'gamecrowds reject', 'gamecrowds edit-comps'):
            self.assertIn(command, text)
        self.assertIn('Never invent contact details', text)


class ClaudeDesktopManifest(unittest.TestCase):
    def setUp(self):
        self.manifest = load(DESKTOP / 'manifest.json')

    def test_manifest_passes_the_v0_3_rules_and_matches_the_version(self):
        BUILD['validate_manifest'](self.manifest)
        self.assertEqual(self.manifest['manifest_version'], '0.3')
        self.assertEqual(self.manifest['name'], 'gamecrowds')
        self.assertEqual(self.manifest['version'], version())
        self.assertEqual(self.manifest['version'], gamecrowds.__version__)
        self.assertEqual(self.manifest['license'], 'AGPL-3.0-or-later')
        self.assertEqual(self.manifest['server']['type'], 'python')
        self.assertEqual(self.manifest['compatibility']['runtimes']['python'], '>=3.10')

    def test_tools_match_the_server_exactly(self):
        names = [tool['name'] for tool in self.manifest['tools']]
        self.assertEqual(len(SERVER_TOOLS), 17)
        self.assertEqual(len(names), 17)
        self.assertEqual(sorted(names), sorted(SERVER_TOOLS))
        self.assertTrue(all(tool.get('description') for tool in self.manifest['tools']))

    def test_keys_are_optional_sensitive_settings(self):
        config = self.manifest['user_config']
        # One optional key keeps setup simple. Live Twitch and IGDB scans run from the command line instead.
        self.assertEqual(sorted(config), ['youtube_api_key'])
        for field in config.values():
            self.assertIs(field['sensitive'], True)
            self.assertIs(field['required'], False)
            self.assertNotIn('default', field)
        env = self.manifest['server']['mcp_config']['env']
        self.assertEqual(env['GAMECROWDS_YOUTUBE_API_KEY'], '${user_config.youtube_api_key}')
        self.assertFalse([name for name in env if 'TWITCH' in name or 'DOSSIER' in name])
        self.assertFalse([url for url in self.manifest['privacy_policies'] if 'twitch' in url])
        self.assertEqual(DESKTOP_MAIN['OPTIONAL_SETTINGS'], ('GAMECROWDS_YOUTUBE_API_KEY',))
        self.assertEqual(
            DESKTOP_MAIN['DISABLED_SETTINGS'],
            (
                'GAMECROWDS_ENABLE_DOSSIER_LIVE',
                'GAMECROWDS_ENABLE_PAID_LIVE',
                'DATAFORSEO_API_KEY',
                'DATAFORSEO_LOGIN',
                'DATAFORSEO_PASSWORD',
            ),
        )

    def test_launcher_removes_the_live_dossier_switch_before_serving(self):
        # A Windows user-level GAMECROWDS_ENABLE_DOSSIER_LIVE=1 must not turn on live scans inside Claude Desktop.
        seen = {}

        def fake_serve():
            seen['live'] = os.environ.get('GAMECROWDS_ENABLE_DOSSIER_LIVE', 'absent')
            return 0

        with mock.patch.dict(os.environ, {'GAMECROWDS_ENABLE_DOSSIER_LIVE': '1'}),                 mock.patch.object(sys, 'path', list(sys.path)),                 mock.patch.object(mcp_server, 'serve', fake_serve):
            self.assertEqual(DESKTOP_MAIN['main'](), 0)
        self.assertEqual(seen['live'], 'absent')

    def test_validator_refuses_bad_manifests(self):
        cases = []
        literal = copy.deepcopy(self.manifest)
        literal['server']['mcp_config']['env']['GAMECROWDS_YOUTUBE_API_KEY'] = 'a-real-looking-key'
        cases.append((literal, 'never a literal'))
        unknown = dict(self.manifest, homepage_url='https://example.com')
        cases.append((unknown, 'unknown fields'))
        plain = copy.deepcopy(self.manifest)
        plain['user_config']['youtube_api_key']['sensitive'] = False
        cases.append((plain, 'must be sensitive'))
        dangling = copy.deepcopy(self.manifest)
        dangling['server']['mcp_config']['env']['GAMECROWDS_YOUTUBE_API_KEY'] = '${user_config.missing}'
        cases.append((dangling, 'names no user_config'))
        old = dict(self.manifest, manifest_version='0.2')
        cases.append((old, 'manifest_version'))
        server_type = copy.deepcopy(self.manifest)
        server_type['server']['type'] = 'uv'
        cases.append((server_type, 'server.type'))
        for manifest, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(BundleError, message):
                BUILD['validate_manifest'](manifest)


class NoStoredSecrets(unittest.TestCase):
    def test_integration_files_hold_no_credentials(self):
        for name in INTEGRATION_FILES:
            if name.startswith('integrations/'):
                text = (ROOT / name).read_text(encoding='utf-8')
                self.assertIsNone(SECRET_SHAPES.search(text), name)

    def test_reader_facing_files_skip_em_dashes_and_semicolons(self):
        for name in ('README.md', *(n for n in INTEGRATION_FILES if n.endswith('.md'))):
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertNotIn('—', text, name)
            self.assertNotIn(';', text, name)


class SetupDocs(unittest.TestCase):
    DOCS = ('README.md', 'integrations/claude-code/README.md', 'integrations/claude-desktop/README.md',
            'integrations/claude-code/skills/find-indie-creators/SKILL.md')

    def read(self, name):
        return (ROOT / name).read_text(encoding='utf-8')

    def test_live_dossier_docs_name_every_provider_switch(self):
        for name in ('README.md', 'integrations/claude-code/README.md',
                     'integrations/claude-code/skills/find-indie-creators/SKILL.md'):
            text = self.read(name)
            for switch in LIVE_SWITCHES:
                self.assertIn(switch, text, name)
        skill = self.read('integrations/claude-code/skills/find-indie-creators/SKILL.md')
        self.assertIn('not `GAMECROWDS_ENABLE_DOSSIER_LIVE`', skill)
        self.assertIn('Twitch and IGDB report scans', self.read('integrations/claude-code/README.md'))
        self.assertIn('gamecrowds scan <app id> --run RUN --live --providers twitch igdb',
                      self.read('integrations/claude-desktop/README.md'))

    def test_every_setup_doc_says_what_data_leaves_the_machine(self):
        for name in self.DOCS:
            text = self.read(name)
            self.assertIn('Nothing is sent to any GameCrowds server.', text, name)
            self.assertIn('tag searches and game-name lookups, with no key', text, name)
            self.assertIn('game and comp titles as search queries', text, name)


class Release(unittest.TestCase):
    def test_release_allowlist_and_source_manifest_carry_the_integrations(self):
        files = set(RELEASE['FILES'])
        manifest_in = (ROOT / 'MANIFEST.in').read_text(encoding='utf-8').splitlines()
        for name in INTEGRATION_FILES:
            self.assertIn(name, files)
            self.assertIn('include ' + name, manifest_in)

    def test_readme_points_to_both_integrations(self):
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('integrations/claude-code', text)
        self.assertIn('integrations/claude-desktop', text)
        self.assertIn('tools/build_mcpb.py', text)


def call_server(folder, env_overrides, home, tool='quota_status', arguments=None):
    """Start the extracted bundle's launcher as Claude Desktop would and call one tool (quota_status by default)."""
    manifest = load(folder / 'manifest.json')
    config = manifest['server']['mcp_config']
    env = {k: v for k, v in os.environ.items()
           if not k.startswith('GAMECROWDS_') and k not in ('YOUTUBE_API_KEY', 'PYTHONPATH')}
    env.update({k: v.replace('${__dirname}', str(folder)) for k, v in config['env'].items()})
    env.update(env_overrides, GAMECROWDS_HOME=str(home))
    args = [arg.replace('${__dirname}', str(folder)) for arg in config['args']]
    messages = [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': tool, 'arguments': arguments or {}}},
    ]
    done = subprocess.run([sys.executable, *args], input=''.join(json.dumps(m) + '\n' for m in messages).encode('utf-8'),
                          capture_output=True, cwd=folder.parent, env=env, timeout=60)
    assert done.returncode == 0, done.stderr.decode('utf-8', 'replace')
    replies = {r['id']: r for r in map(json.loads, done.stdout.decode('utf-8').splitlines())}
    result = replies[2]['result']
    return result['structuredContent'] if tool == 'quota_status' else result


class Bundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(prefix='gamecrowds-mcpb-test-')
        cls.work = Path(cls.scratch.name).resolve()
        cls.bundle, cls.names = BUILD['build'](cls.work / 'gamecrowds.mcpb')

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def test_build_writes_a_checked_zip_with_the_manifest(self):
        self.assertTrue(zipfile.is_zipfile(self.bundle))
        self.assertEqual(sorted(self.names), sorted(SERVER_TOOLS))
        with zipfile.ZipFile(self.bundle) as archive:
            members = archive.namelist()
            self.assertEqual(archive.read('manifest.json'), (DESKTOP / 'manifest.json').read_bytes())
            self.assertEqual(archive.read('server/lib/gamecrowds/mcp_server.py'),
                             (ROOT / 'src/gamecrowds/mcp_server.py').read_bytes())
        self.assertIn('server/main.py', members)
        self.assertIn('LICENSE', members)
        self.assertIn('NOTICE', members)
        self.assertEqual(members, sorted(members))
        self.assertFalse([m for m in members if 'data/' in m or m.endswith(('.pyc', '.env'))])
        self.assertEqual(BUILD['check'](self.bundle, smoke=False), self.names)

    def test_build_is_deterministic_and_never_overwrites(self):
        again, _ = BUILD['build'](self.work / 'again.mcpb', smoke=False)
        self.assertEqual(again.read_bytes(), self.bundle.read_bytes())
        with self.assertRaises(FileExistsError):
            BUILD['build'](again, smoke=False)

    def test_check_refuses_a_bundle_whose_tools_drift_from_the_server(self):
        manifest = load(DESKTOP / 'manifest.json')
        dropped = copy.deepcopy(manifest)
        dropped['tools'].pop()
        renamed = copy.deepcopy(manifest)
        renamed['tools'][0]['name'] = 'find_comps_v2'
        for label, changed, message in (('dropped', dropped, 'lists 16 tools'), ('renamed', renamed, 'differ from the server')):
            with self.subTest(label):
                tampered = self.work / ('tampered-%s.mcpb' % label)
                with zipfile.ZipFile(self.bundle) as source, zipfile.ZipFile(tampered, 'w') as target:
                    for info in source.infolist():
                        data = source.read(info)
                        if info.filename == 'manifest.json':
                            data = json.dumps(changed, indent=2).encode('utf-8')
                        target.writestr(info, data)
                with self.assertRaisesRegex(BundleError, message):
                    BUILD['check'](tampered)

    def test_blank_settings_read_as_not_set(self):
        folder = self.work / 'extracted'
        if not folder.exists():
            with zipfile.ZipFile(self.bundle) as archive:
                archive.extractall(folder)
        for label, value, expected in (('placeholder', '${user_config.youtube_api_key}', False),
                                       ('empty', '', False), ('set', 'invented-test-key', True)):
            with self.subTest(label):
                home = self.work / ('home-' + label)
                result = call_server(folder, {'GAMECROWDS_YOUTUBE_API_KEY': value}, home)
                self.assertIs(result['key_set'], expected)
        shutil.rmtree(folder)

    def test_bundle_ignores_a_live_dossier_switch_in_the_environment(self):
        folder = self.work / 'extracted-live'
        with zipfile.ZipFile(self.bundle) as archive:
            archive.extractall(folder)
        arguments = {'target': '620', 'live': True, 'run': 'run-that-does-not-exist', 'providers': ['igdb']}
        result = call_server(folder, {'GAMECROWDS_ENABLE_DOSSIER_LIVE': '1'}, self.work / 'home-live',
                             tool='dossier_scan', arguments=arguments)
        text = json.dumps(result)
        self.assertTrue(result.get('isError'), text)
        self.assertIn('Enable local report scans', text)
        shutil.rmtree(folder)

    def test_command_line_builds_and_checks(self):
        tool = str(ROOT / 'tools' / 'build_mcpb.py')
        out = self.work / 'cli.mcpb'
        built = subprocess.run([sys.executable, '-I', '-B', tool, '--out', str(out), '--no-smoke'],
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(built.returncode, 0, built.stderr)
        self.assertIn('with 17 tools', built.stdout)
        checked = subprocess.run([sys.executable, '-I', '-B', tool, '--check', str(out)],
                                 capture_output=True, text=True, timeout=60)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        refused = subprocess.run([sys.executable, '-I', '-B', tool, '--out', str(out)],
                                 capture_output=True, text=True, timeout=60)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(out.read_bytes(), self.bundle.read_bytes())


if __name__ == '__main__':
    unittest.main()
