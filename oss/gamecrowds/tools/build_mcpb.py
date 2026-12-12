"""Build and verify the GameCrowds Claude Desktop extension (.mcpb). Standard library only.

The bundle carries integrations/claude-desktop/manifest.json, its launcher, the GameCrowds package files
named by the release allowlist in tools/release.py, and the license notices. The archive is written
deterministically: sorted entries, a fixed timestamp and fixed permissions.

Verification checks the manifest against the MCPB manifest v0.3 rules, checks version parity with
pyproject.toml and the bundled package, then starts the bundled server from a temporary copy and compares
its live tools/list answer with the manifest's tools. tools/list makes no network call.

    python tools/build_mcpb.py --out /absolute/path/gamecrowds-0.1.0.mcpb
    python tools/build_mcpb.py --check /absolute/path/gamecrowds-0.1.0.mcpb
"""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).absolute().parents[1]
DESKTOP = ROOT / 'integrations' / 'claude-desktop'
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
FILE_MODE = 0o100644
MANIFEST_VERSION = '0.3'
SEMVER = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$')

# Field rules from the official MCPB manifest v0.3 JSON schema (modelcontextprotocol/mcpb,
# schemas/mcpb-manifest-v0.3.schema.json), where every object rejects unknown keys.
TOP_LEVEL_KEYS = {
    '$schema', '_meta', 'author', 'compatibility', 'description', 'display_name', 'documentation', 'dxt_version',
    'homepage', 'icon', 'icons', 'keywords', 'license', 'localization', 'long_description', 'manifest_version',
    'name', 'privacy_policies', 'prompts', 'prompts_generated', 'repository', 'screenshots', 'server', 'support',
    'tools', 'tools_generated', 'user_config', 'version',
}
REQUIRED_KEYS = ('manifest_version', 'name', 'version', 'description', 'author', 'server')
STRING_KEYS = ('name', 'version', 'description', 'display_name', 'long_description', 'license', 'icon')
URL_KEYS = ('homepage', 'documentation', 'support')
SERVER_TYPES = {'python', 'node', 'binary'}
PLATFORMS = {'darwin', 'win32', 'linux'}
USER_CONFIG_KEYS = {'type', 'title', 'description', 'required', 'default', 'multiple', 'sensitive', 'min', 'max'}
USER_CONFIG_TYPES = {'string', 'number', 'boolean', 'directory', 'file'}
PLACEHOLDER = re.compile(r'\$\{([^}]*)\}')
SECRET_NAME = re.compile(r'KEY|SECRET|TOKEN|PASSWORD|CLIENT_ID', re.IGNORECASE)
FIXED_ENV = {'PYTHONPATH': '${__dirname}/server/lib', 'PYTHONDONTWRITEBYTECODE': '1'}
EXPECTED_TOOL_COUNT = 17


class BundleError(ValueError):
    pass


def release_files(root=ROOT):
    return runpy.run_path(str(root / 'tools' / 'release.py'))['FILES']


def project_version(root=ROOT):
    text = (root / 'pyproject.toml').read_text(encoding='utf-8')
    project = re.search(r'^\[project\]\s*$(.*?)(?=^\[|\Z)', text, re.MULTILINE | re.DOTALL)
    found = project and re.search(r'^version\s*=\s*"([^"]+)"\s*$', project.group(1), re.MULTILINE)
    if not found:
        raise BundleError('pyproject.toml has no [project] version')
    return found.group(1)


def package_version(init_text):
    found = re.search(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]\s*$", init_text, re.MULTILINE)
    if not found:
        raise BundleError('gamecrowds/__init__.py has no __version__')
    return found.group(1)


def bundle_entries(root=ROOT):
    """(archive name, source path) for every bundle member, sorted by archive name."""
    desktop = root / 'integrations' / 'claude-desktop'
    entries = {
        'manifest.json': desktop / 'manifest.json',
        'server/main.py': desktop / 'server' / 'main.py',
        'README.md': desktop / 'README.md',
        'LICENSE': root / 'LICENSE',
        'NOTICE': root / 'NOTICE',
    }
    for name in release_files(root):
        if name.startswith('src/gamecrowds/'):
            entries['server/lib/' + name.removeprefix('src/')] = root / name
    for name, path in entries.items():
        if not path.is_file() or path.is_symlink():
            raise BundleError(f'Expected a regular bundle source file: {name}')
    return sorted(entries.items())


def _is_url(value, *, https_only=False):
    return isinstance(value, str) and re.match(r'^https://' if https_only else r'^https?://', value) is not None


def _string_list(value, where):
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise BundleError(f'{where} must be a list of strings')


def _only(mapping, allowed, where):
    if not isinstance(mapping, dict):
        raise BundleError(f'{where} must be an object')
    unknown = set(mapping) - set(allowed)
    if unknown:
        raise BundleError(f'{where} has unknown fields: {", ".join(sorted(unknown))}')


def validate_manifest(manifest, members=None):
    """Check a parsed manifest against the MCPB v0.3 field rules and GameCrowds' own release rules.
    members, when given, is the set of archive names, used to check that referenced files exist."""
    _only(manifest, TOP_LEVEL_KEYS, 'manifest')
    for key in REQUIRED_KEYS:
        if key not in manifest:
            raise BundleError(f'manifest is missing {key}')
    if manifest['manifest_version'] != MANIFEST_VERSION:
        raise BundleError(f'manifest_version must be "{MANIFEST_VERSION}"')
    for key in STRING_KEYS:
        if key in manifest and not (isinstance(manifest[key], str) and manifest[key].strip()):
            raise BundleError(f'{key} must be a non-empty string')
    for key in URL_KEYS:
        if key in manifest and not _is_url(manifest[key]):
            raise BundleError(f'{key} must be a URL')
    if not SEMVER.match(manifest['version']):
        raise BundleError('version must be a semantic version')

    author = manifest['author']
    _only(author, {'name', 'email', 'url'}, 'author')
    if not isinstance(author.get('name'), str) or not author['name'].strip():
        raise BundleError('author.name is required')
    if 'url' in author and not _is_url(author['url']):
        raise BundleError('author.url must be a URL')
    if 'repository' in manifest:
        repository = manifest['repository']
        _only(repository, {'type', 'url'}, 'repository')
        if not isinstance(repository.get('type'), str) or not _is_url(repository.get('url')):
            raise BundleError('repository needs a type and a URL')
    for key in ('keywords', 'screenshots'):
        if key in manifest:
            _string_list(manifest[key], key)
    if 'privacy_policies' in manifest:
        _string_list(manifest['privacy_policies'], 'privacy_policies')
        if not all(_is_url(url, https_only=True) for url in manifest['privacy_policies']):
            raise BundleError('privacy_policies must be https URLs')
    for key in ('tools_generated', 'prompts_generated'):
        if key in manifest and type(manifest[key]) is not bool:
            raise BundleError(f'{key} must be a boolean')

    tools = manifest.get('tools', [])
    if not isinstance(tools, list):
        raise BundleError('tools must be a list')
    for tool in tools:
        _only(tool, {'name', 'description'}, 'tools[]')
        if not isinstance(tool.get('name'), str) or not tool['name']:
            raise BundleError('every tool needs a name')
        if 'description' in tool and not isinstance(tool['description'], str):
            raise BundleError('tool descriptions must be strings')
    names = [tool['name'] for tool in tools]
    if len(names) != len(set(names)):
        raise BundleError('tool names must be unique')

    if 'compatibility' in manifest:
        compatibility = manifest['compatibility']
        _only(compatibility, {'claude_desktop', 'platforms', 'runtimes'}, 'compatibility')
        if 'platforms' in compatibility:
            _string_list(compatibility['platforms'], 'compatibility.platforms')
            if not set(compatibility['platforms']) <= PLATFORMS:
                raise BundleError('compatibility.platforms has an unknown platform')
        if 'runtimes' in compatibility:
            _only(compatibility['runtimes'], {'python', 'node'}, 'compatibility.runtimes')

    user_config = manifest.get('user_config', {})
    if not isinstance(user_config, dict):
        raise BundleError('user_config must be an object')
    for key, field in user_config.items():
        _only(field, USER_CONFIG_KEYS, f'user_config.{key}')
        for required in ('type', 'title', 'description'):
            if required not in field:
                raise BundleError(f'user_config.{key} is missing {required}')
        if field['type'] not in USER_CONFIG_TYPES:
            raise BundleError(f'user_config.{key} has an unknown type')
        for flag in ('required', 'multiple', 'sensitive'):
            if flag in field and type(field[flag]) is not bool:
                raise BundleError(f'user_config.{key}.{flag} must be a boolean')
        if SECRET_NAME.search(key) and field.get('sensitive') is not True:
            raise BundleError(f'user_config.{key} holds a credential and must be sensitive')

    server = manifest['server']
    _only(server, {'type', 'entry_point', 'mcp_config'}, 'server')
    for key in ('type', 'entry_point', 'mcp_config'):
        if key not in server:
            raise BundleError(f'server is missing {key}')
    if server['type'] not in SERVER_TYPES:
        raise BundleError('server.type must be python, node or binary')
    config = server['mcp_config']
    _only(config, {'command', 'args', 'env', 'platform_overrides'}, 'server.mcp_config')
    configs = [('server.mcp_config', config)]
    for platform, override in config.get('platform_overrides', {}).items():
        if platform not in PLATFORMS:
            raise BundleError(f'unknown platform override: {platform}')
        _only(override, {'command', 'args', 'env'}, f'platform_overrides.{platform}')
        configs.append((f'platform_overrides.{platform}', override))
    if not isinstance(config.get('command'), str) or not config['command']:
        raise BundleError('server.mcp_config.command is required')
    referenced = []
    for where, part in configs:
        if 'command' in part and not isinstance(part['command'], str):
            raise BundleError(f'{where}.command must be a string')
        if 'args' in part:
            _string_list(part['args'], f'{where}.args')
            referenced += part['args']
        env = part.get('env', {})
        if not isinstance(env, dict):
            raise BundleError(f'{where}.env must be an object')
        for name, value in env.items():
            if not isinstance(value, str):
                raise BundleError(f'{where}.env.{name} must be a string')
            if name in FIXED_ENV:
                if value != FIXED_ENV[name]:
                    raise BundleError(f'{where}.env.{name} must be {FIXED_ENV[name]}')
            elif not re.fullmatch(r'\$\{user_config\.[A-Za-z0-9_]+\}', value):
                raise BundleError(f'{where}.env.{name} must come from user_config, never a literal value')
            referenced.append(value)
    for value in referenced:
        for placeholder in PLACEHOLDER.findall(value):
            if placeholder.startswith('user_config.'):
                if placeholder.removeprefix('user_config.') not in user_config:
                    raise BundleError(f'${{{placeholder}}} names no user_config field')
            elif placeholder not in ('__dirname', 'HOME', 'DESKTOP', 'DOCUMENTS', 'DOWNLOADS', 'pathSeparator', '/'):
                raise BundleError(f'unknown placeholder ${{{placeholder}}}')

    if members is not None:
        if server['entry_point'] not in members:
            raise BundleError(f'entry_point is not in the bundle: {server["entry_point"]}')
        for value in referenced:
            if value.startswith('${__dirname}/'):
                path = value.removeprefix('${__dirname}/')
                if path not in members and not any(member.startswith(path.rstrip('/') + '/') for member in members):
                    raise BundleError(f'referenced path is not in the bundle: {path}')
    return names


def server_tools(extracted, manifest):
    """Start the bundled server the way the manifest does and return (serverInfo, tool names) from a live
    initialize and tools/list exchange. Optional settings are passed unexpanded, as a blank user_config."""
    config = manifest['server']['mcp_config']
    env = {name: value for name, value in os.environ.items()
           if not name.startswith('GAMECROWDS_') and name not in ('YOUTUBE_API_KEY', 'PYTHONPATH')}
    env.update({name: value.replace('${__dirname}', str(extracted)) for name, value in config.get('env', {}).items()})
    env['GAMECROWDS_HOME'] = str(extracted.parent / 'home')
    args = [arg.replace('${__dirname}', str(extracted)) for arg in config['args']]
    messages = [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
         'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'build_mcpb', 'version': '0'}}},
        {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
    ]
    stdin = ''.join(json.dumps(message) + '\n' for message in messages)
    done = subprocess.run([sys.executable, *args], input=stdin.encode('utf-8'), capture_output=True,
                          cwd=extracted.parent, env=env, timeout=60)
    if done.returncode != 0:
        raise BundleError('The bundled server failed to start: ' + done.stderr.decode('utf-8', 'replace')[-500:])
    replies = {reply.get('id'): reply for reply in map(json.loads, done.stdout.decode('utf-8').splitlines())}
    try:
        info = replies[1]['result']['serverInfo']
        names = [tool['name'] for tool in replies[2]['result']['tools']]
    except (KeyError, TypeError):
        raise BundleError('The bundled server gave no initialize or tools/list answer') from None
    return info, names


def check(bundle, root=ROOT, *, smoke=True):
    """Verify a built .mcpb archive. Returns the manifest's tool names."""
    bundle = Path(bundle)
    with zipfile.ZipFile(bundle) as archive:
        infos = archive.infolist()
        members = [info.filename for info in infos]
        if len(members) != len(set(members)):
            raise BundleError('The bundle has duplicate entries')
        for info in infos:
            path = PurePosixPath(info.filename)
            if info.is_dir() or path.is_absolute() or '..' in path.parts or '\\' in info.filename:
                raise BundleError(f'Unsafe bundle entry: {info.filename}')
        expected = [name for name, _ in bundle_entries(root)]
        if members != expected:
            raise BundleError(f'Unexpected bundle inventory: added {sorted(set(members) - set(expected))}, '
                              f'missing {sorted(set(expected) - set(members))}')
        manifest = json.loads(archive.read('manifest.json').decode('utf-8'))
        bundled_version = package_version(archive.read('server/lib/gamecrowds/__init__.py').decode('utf-8'))
        names = validate_manifest(manifest, set(members))
        version = project_version(root)
        if manifest['version'] != version or bundled_version != version:
            raise BundleError(f'Version mismatch: manifest {manifest["version"]}, package {bundled_version}, '
                              f'pyproject {version}')
        if len(names) != EXPECTED_TOOL_COUNT:
            raise BundleError(f'The manifest lists {len(names)} tools, expected {EXPECTED_TOOL_COUNT}')
        if smoke:
            with tempfile.TemporaryDirectory(prefix='gamecrowds-mcpb-') as scratch:
                extracted = Path(scratch).resolve() / 'extension'
                archive.extractall(extracted)
                info, live = server_tools(extracted, manifest)
            if info.get('name') != manifest['name'] or info.get('version') != version:
                raise BundleError(f'The bundled server reports {info}, expected {manifest["name"]} {version}')
            if sorted(live) != sorted(names) or len(live) != len(names):
                raise BundleError(f'Manifest tools differ from the server: manifest only {sorted(set(names) - set(live))}, '
                                  f'server only {sorted(set(live) - set(names))}')
    return names


def build(output, root=ROOT, *, smoke=True):
    """Write the .mcpb archive to output (which must not exist yet), then verify it. A bundle that fails
    verification is removed."""
    output = Path(output).absolute()
    if '..' in output.parts:
        raise BundleError('The output path must not contain parent traversal')
    if not output.parent.is_dir():
        raise BundleError(f'The output folder does not exist: {output.parent}')
    validate_manifest(json.loads((root / 'integrations/claude-desktop/manifest.json').read_text(encoding='utf-8')))
    entries = bundle_entries(root)
    with open(output, 'xb') as stream:
        try:
            with zipfile.ZipFile(stream, 'w') as archive:
                for name, path in entries:
                    info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.create_system = 3
                    info.external_attr = FILE_MODE << 16
                    archive.writestr(info, path.read_bytes(), compresslevel=9)
        except BaseException:
            stream.close()
            output.unlink()
            raise
    try:
        names = check(output, root, smoke=smoke)
    except BaseException:
        output.unlink()
        raise
    return output, names


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out', type=Path, help='path of the .mcpb file to write (must not exist yet)')
    mode.add_argument('--check', type=Path, help='verify an existing .mcpb file')
    parser.add_argument('--no-smoke', action='store_true', help='skip starting the bundled server')
    args = parser.parse_args(argv)
    try:
        if args.out:
            output, names = build(args.out, smoke=not args.no_smoke)
            print(f'Built {output} with {len(names)} tools')
        else:
            names = check(args.check, smoke=not args.no_smoke)
            print(f'Checked {args.check} with {len(names)} tools')
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        parser.exit(1, f'MCPB build: {error}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
