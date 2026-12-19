"""Stage and verify the exact local GameCrowds release file set."""
import argparse
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile


ROOT = Path(__file__).absolute().parents[1]
DOSSIER_TEST_RESOURCE = Path("tests/dossier-v1")
DOSSIER_FIXTURE_HASHES = {
    "schema.json": "bc0fcd77b9b5d896d0c732af7cfc3a24b58ab67cb78b9c5bcc6d1f7a72a6a00b",
    "cases.synthetic.json": "54c8340cd96227efceaa717fac752d584accd0768525d89d40a91f2c10abf65f",
    "expected.synthetic.json": "cc971a9756411c5e1eb1441425f799eaec115bad14cde716a351953be0d208c1",
}
MAX_DOSSIER_FIXTURE_BYTES = 2 * 1024 * 1024
FILES = (
    ".env.example",
    ".gitattributes",
    ".github/workflows/verify.yml",
    ".gitignore",
    "BENCHMARK.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "MANIFEST.in",
    "NOTICE",
    "PACKAGE-CONTENTS.md",
    "README.md",
    "SECURITY.md",
    "THIRD-PARTY-NOTICES.md",
    "docs/assets/cli-comps.png",
    "docs/assets/cli-version-status.png",
    "docs/assets/gamecrowds-hero-banner.webp",
    "docs/assets/mcp-dossier-preview.webp",
    "docs/assets/setup-claude-code.webp",
    "docs/assets/web-game-dossier.png",
    "docs/assets/web-try-lookup.png",
    "integrations/claude-code/.claude-plugin/marketplace.json",
    "integrations/claude-code/.claude-plugin/plugin.json",
    "integrations/claude-code/.mcp.json",
    "integrations/claude-code/README.md",
    "integrations/claude-code/skills/find-indie-creators/SKILL.md",
    "integrations/claude-desktop/README.md",
    "integrations/claude-desktop/manifest.json",
    "integrations/claude-desktop/server/main.py",
    "pyproject.toml",
    "src/gamecrowds/__init__.py",
    "src/gamecrowds/__main__.py",
    "src/gamecrowds/bluesky.py",
    "src/gamecrowds/c1.py",
    "src/gamecrowds/cli.py",
    "src/gamecrowds/comps.py",
    "src/gamecrowds/config.py",
    "src/gamecrowds/dataforseo.py",
    "src/gamecrowds/devchan.py",
    "src/gamecrowds/dossier.py",
    "src/gamecrowds/dossier_service.py",
    "src/gamecrowds/dossier_sources.py",
    "src/gamecrowds/dossier_store.py",
    "src/gamecrowds/dossier_transport.py",
    "src/gamecrowds/games.py",
    "src/gamecrowds/genre.py",
    "src/gamecrowds/idf.py",
    "src/gamecrowds/matching.py",
    "src/gamecrowds/mcp_server.py",
    "src/gamecrowds/names.py",
    "src/gamecrowds/service.py",
    "src/gamecrowds/steam.py",
    "src/gamecrowds/store.py",
    "src/gamecrowds/youtube.py",
    "src/gamecrowds/youtube_rss.py",
    "tests/dossier-v1/cases.synthetic.json",
    "tests/dossier-v1/expected.synthetic.json",
    "tests/dossier-v1/schema.json",
    "tests/fixtures/dataforseo_content_analysis_synthetic.json",
    "tests/fixtures/dossier_world.py",
    "tests/fixtures/idf_corpus_synthetic.json",
    "tests/fixtures/world.py",
    "tests/helpers.py",
    "tests/standin.py",
    "tests/test_dataforseo.py",
    "tests/test_dossier_contract.py",
    "tests/test_dossier_pipeline.py",
    "tests/test_dossier_sources.py",
    "tests/test_endpoints.py",
    "tests/test_idf.py",
    "tests/test_integrations.py",
    "tests/test_mcp_and_e2e.py",
    "tests/test_release.py",
    "tests/test_repo_docs.py",
    "tests/test_round2.py",
    "tests/test_round3.py",
    "tests/test_round4.py",
    "tests/test_rules.py",
    "tests/test_service.py",
    "tests/test_track109_parity_and_hardening.py",
    "tests/test_track131_privacy_ttl_suppression.py",
    "tests/test_track87_hardening.py",
    "tests/test_youtube_client.py",
    "tools/build_mcpb.py",
    "tools/installed_smoke.py",
    "tools/release.py",
)

DIRECTORIES = {
    parent.as_posix()
    for name in FILES
    for parent in Path(name).parents
    if parent != Path(".")
}


def _is_macos_system_link(path):
    if sys.platform != "darwin":
        return False
    raw = path.as_posix()
    try:
        if raw == "/var":
            return os.readlink(raw) == "private/var"
        if raw == "/tmp":
            return os.readlink(raw) == "private/tmp"
    except OSError:
        return False
    return False


def metadata(path, *, allow_macos_system_link=False):
    entry = path.lstat()
    if stat.S_ISLNK(entry.st_mode) or (
        (getattr(entry, "st_file_attributes", 0) or 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        if allow_macos_system_link and _is_macos_system_link(path):
            return path.stat()
        raise ValueError(f"Linked path is not allowed: {path}")
    return entry


def directory(path):
    for part in (*reversed(path.parents), path):
        if not stat.S_ISDIR(metadata(part, allow_macos_system_link=part in path.parents).st_mode):
            raise ValueError(f"Expected a directory: {part}")


def absolute_path(value):
    if ".." in value.parts or value.anchor and not value.is_absolute():
        raise ValueError("Paths must not contain parent traversal or a drive-relative prefix")
    return value.absolute()


def check_env_example(path):
    names = {
        "GAMECROWDS_YOUTUBE_API_KEY=", "YOUTUBE_API_KEY=", "GAMECROWDS_HOME=", "GAMECROWDS_IDF_PATH=",
        "GAMECROWDS_DAILY_SEARCHES=", "GAMECROWDS_DAILY_UNITS=",
        "GAMECROWDS_ENABLE_DOSSIER_LIVE=", "GAMECROWDS_ENABLE_PAID_LIVE=",
        "DATAFORSEO_API_KEY=", "DATAFORSEO_LOGIN=", "DATAFORSEO_PASSWORD=",
        *("GAMECROWDS_DOSSIER_" + suffix + "=" for suffix in (
            "STEAM_MANUAL", "REVIEW_LINKS", "REVIEW_HOSTS", "STEAM_LOCALES", "YOUTUBE", "TWITCH",
            "IGDB_NONCOMMERCIAL", "IGDB_COMMERCIAL", "IGDB_COMMERCIAL_ATTESTED",
            "TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "EXPORT_STEAM", "EXPORT_OWNER",
            "EXPORT_YOUTUBE", "EXPORT_TWITCH", "YOUTUBE_SEARCHES", "YOUTUBE_READS",
            "TWITCH_PAGES", "IGDB_REQUESTS",
        )),
    }
    try:
        with path.open(encoding="utf-8") as stream:
            text = stream.read(4097)
    except UnicodeError:
        raise ValueError("Expected a UTF-8, blank .env.example") from None
    settings = [line for line in text.splitlines() if line and not line.startswith("#")]
    if len(text) > 4096 or len(settings) != len(names) or set(settings) != names:
        raise ValueError("Expected blank GameCrowds settings in .env.example")


def verified_dossier_fixture(name, stream):
    contents = stream.read(MAX_DOSSIER_FIXTURE_BYTES + 1)
    if len(contents) > MAX_DOSSIER_FIXTURE_BYTES or sha256(contents).hexdigest() != DOSSIER_FIXTURE_HASHES[name]:
        raise ValueError(f"Dossier fixture hash mismatch: {name}")
    return contents


def read_dossier_fixtures(source, *, staged_only=False):
    source = absolute_path(source)
    directory(source)
    fixtures = source / DOSSIER_TEST_RESOURCE
    if not staged_only and not os.path.lexists(fixtures):
        if source.name != "gamecrowds" or source.parent.name != "oss":
            raise ValueError("Dossier fixtures require a staged package or the repository's oss/gamecrowds layout")
        fixtures = source.parent.parent / "shared/dossier/v1"
    directory(fixtures)
    contents = {}
    for name in DOSSIER_FIXTURE_HASHES:
        path = fixtures / name
        if not stat.S_ISREG(metadata(path).st_mode):
            raise ValueError(f"Expected a regular dossier fixture: {name}")
        with path.open("rb") as stream:
            contents[name] = verified_dossier_fixture(name, stream)
    return contents


def stage(source, output):
    output = absolute_path(output)
    source = absolute_path(source)
    if output.is_relative_to(source):
        raise ValueError("The output must be outside the source package")
    directory(output.parent)
    if os.path.lexists(output):
        raise ValueError(f"The output already exists: {output}")
    dossier = {
        (DOSSIER_TEST_RESOURCE / name).as_posix(): data
        for name, data in read_dossier_fixtures(source).items()
    }
    for name in FILES:
        if name in dossier:
            continue
        path = source / name
        directory(path.parent)
        if not stat.S_ISREG(metadata(path).st_mode):
            raise ValueError(f"Expected a regular release source file: {name}")
    check_env_example(source / ".env.example")
    output.mkdir()
    for name in FILES:
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as outgoing:
            if name in dossier:
                outgoing.write(dossier[name])
            else:
                with (source / name).open("rb") as incoming:
                    shutil.copyfileobj(incoming, outgoing)
    return output


def check(candidate):
    directory(candidate)
    actual = set()
    pending = [candidate]
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(candidate).as_posix()
            mode = metadata(path).st_mode
            if stat.S_ISDIR(mode) and name in DIRECTORIES:
                pending.append(path)
            elif not stat.S_ISREG(mode) or name not in FILES:
                raise ValueError(f"Unexpected paths in candidate: {name}")
            else:
                actual.add(name)
    missing = set(FILES) - actual
    if missing:
        raise ValueError(f"Missing release files: {', '.join(sorted(missing))}")
    check_env_example(candidate / ".env.example")
    read_dossier_fixtures(candidate, staged_only=True)
    print(f"Release file set verified ({len(actual)} files)", flush=True)


def archive_directories(files):
    return {parent.as_posix() for name in files for parent in PurePosixPath(name).parents
            if parent != PurePosixPath('.')}


def check_archive(artifact):
    seen_directories = set()

    def remember_directory(name):
        if name in seen_directories:
            raise ValueError(f"Duplicate archive directory: {name}")
        seen_directories.add(name)

    stem = artifact.name.split('-py', 1)[0].removesuffix('.tar.gz')
    if artifact.suffix == '.whl':
        info = f'{stem}.dist-info'
        expected = {name.removeprefix('src/') for name in FILES if name.startswith('src/')}
        expected |= {f'{info}/{name}' for name in (
            'METADATA', 'WHEEL', 'RECORD', 'entry_points.txt', 'top_level.txt', 'licenses/LICENSE', 'licenses/NOTICE',
        )}
        directories = archive_directories(expected)
        names = []
        with zipfile.ZipFile(artifact) as archive:
            for entry in archive.infolist():
                kind = stat.S_IFMT(entry.external_attr >> 16)
                if entry.is_dir():
                    if kind not in (0, stat.S_IFDIR) or entry.filename[:-1] not in directories:
                        raise ValueError(f'Unexpected wheel archive directory: {entry.filename}')
                    remember_directory(entry.filename[:-1])
                elif kind not in (0, stat.S_IFREG) or entry.external_attr & 0x10:
                    raise ValueError(f'Non-regular wheel archive member: {entry.filename}')
                else:
                    names.append(entry.filename)
    else:
        expected = set(FILES) | {'PKG-INFO', 'setup.cfg'}
        expected |= {f'src/gamecrowds.egg-info/{name}' for name in (
            'PKG-INFO', 'SOURCES.txt', 'dependency_links.txt', 'entry_points.txt', 'top_level.txt',
        )}
        directories = {stem} | {f'{stem}/{name}' for name in archive_directories(expected)}
        names = []
        with tarfile.open(artifact, 'r:gz') as archive:
            for entry in archive:
                if entry.isdir():
                    if entry.name not in directories:
                        raise ValueError(f'Unexpected source archive directory: {entry.name}')
                    remember_directory(entry.name)
                elif entry.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or not entry.name.startswith(stem + '/'):
                    raise ValueError(f'Non-regular or unrooted source archive member: {entry.name}')
                else:
                    name = entry.name.removeprefix(stem + '/')
                    names.append(name)
                    fixture = PurePosixPath(name)
                    if fixture.parent == PurePosixPath(DOSSIER_TEST_RESOURCE) and fixture.name in DOSSIER_FIXTURE_HASHES:
                        with archive.extractfile(entry) as stream:
                            verified_dossier_fixture(fixture.name, stream)
    actual = set(names)
    if len(actual) != len(names) or actual != expected:
        raise ValueError(f'Unexpected archive inventory for {artifact.suffix}: '
                         f'added {sorted(actual - expected)}, missing {sorted(expected - actual)}')
    print(f'Checked {artifact.name}: {len(actual)} files', flush=True)


def verify(candidate, wheels):
    wheels = absolute_path(wheels)
    directory(wheels)
    artifacts = candidate.with_name(candidate.name + '-archives')
    artifacts.mkdir()
    env = {
        name: os.environ[name]
        for name in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR")
        if name in os.environ
    }
    env.update(PIP_CONFIG_FILE=os.devnull, PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="gamecrowds-release-") as scratch:
        work = Path(scratch).resolve()
        install_source = stage(candidate, work / "source")
        environment = work / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        scripts = environment / ("Scripts" if os.name == "nt" else "bin")
        python = str(scripts / ("python.exe" if os.name == "nt" else "python"))
        pip = [
            python, "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
            "--no-input", "install", "--no-index", "--no-cache-dir", "--no-deps",
        ]
        subprocess.run(
            [*pip, "--only-binary=:all:", "--find-links", str(wheels), "setuptools>=77", "wheel", "packaging"],
            env=env, cwd=work, check=True,
        )
        forbidden = install_source / 'src/gamecrowds/data/idf-frozen.tsv'
        forbidden.parent.mkdir()
        forbidden.write_text('INVENTED-EXCLUSION-SENTINEL: must never ship\n', encoding='utf-8')
        # Do not install from source implicitly. Inspect the actual captured archives first.
        subprocess.run(
            [python, '-I', '-B', '-c',
             'from setuptools.build_meta import build_sdist, build_wheel; import sys; '
             'output = sys.argv[1]; build_sdist(output); build_wheel(output)', str(artifacts)],
            env=env, cwd=install_source, check=True,
        )
        (archive,) = artifacts.glob('*.tar.gz')
        (wheel,) = artifacts.glob('*.whl')
        check_archive(archive)
        check_archive(wheel)
        subprocess.run([*pip, str(wheel)], env=env, cwd=work, check=True)
        subprocess.run(
            [python, "-I", "-B", str(candidate / "tools/installed_smoke.py")],
            env=env, cwd=work, check=True,
        )
        subprocess.run(
            [python, "-I", "-B", "-m", "unittest", "discover", "-s", "tests"],
            env=env, cwd=candidate, check=True,
        )
    print(f"Offline release verification passed. The staged source and archives are kept at {candidate} and {artifacts}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("stage", "check", "verify"):
        subparser = commands.add_parser(command)
        subparser.add_argument("candidate", type=Path)
        if command == "verify":
            subparser.add_argument("--wheels", type=Path, required=True)
    args = parser.parse_args()
    try:
        candidate = absolute_path(args.candidate)
        if args.command != "check":
            stage(ROOT, candidate)
        check(candidate)
        if args.command == "verify":
            verify(candidate, args.wheels)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Release verification: {error}\n")


if __name__ == "__main__":
    main()
