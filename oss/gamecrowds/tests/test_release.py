"""Exercise the release boundary without a build or a provider call."""
from io import BytesIO
import os
import runpy
import stat
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
import warnings
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "release.py"


class ReleaseBoundary(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(TOOL), *map(str, args)],
            capture_output=True, text=True, timeout=20,
        )

    def test_stage_copies_only_explicit_files_and_detects_an_added_file(self):
        with tempfile.TemporaryDirectory() as scratch:
            output = Path(scratch).resolve() / "candidate"
            staged = self.run_tool("stage", output)
            self.assertEqual(staged.returncode, 0, staged.stderr)
            self.assertFalse((output / "src/gamecrowds/data/idf-frozen.tsv").exists())
            self.assertTrue((output / "tests/fixtures/world.py").is_file())
            for dossier_file in ("tests/fixtures/dossier_world.py", "tests/test_dossier_pipeline.py",
                                 "tests/test_dossier_sources.py", "src/gamecrowds/dossier_transport.py"):
                self.assertEqual((output / dossier_file).read_bytes(), (ROOT / dossier_file).read_bytes())
            self.assertFalse((output / "build").exists())
            for license_file in ("LICENSE", "NOTICE"):
                self.assertTrue((output / license_file).is_file(), license_file)
                self.assertEqual((output / license_file).read_bytes(), (ROOT / license_file).read_bytes())
            self.assertFalse((output / ".env").exists())
            checked = self.run_tool("check", output)
            self.assertEqual(checked.returncode, 0, checked.stderr)
            (output / "unknown.txt").write_text("file outside the allowlist", encoding="utf-8")
            rejected = self.run_tool("check", output)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Unexpected paths", rejected.stderr)

    def test_both_backend_calls_receive_the_original_archive_path(self):
        release = runpy.run_path(str(TOOL))
        with tempfile.TemporaryDirectory() as scratch:
            work = Path(scratch).resolve()
            candidate = release['stage'](ROOT, work / 'candidate with spaces')
            wheels = work / 'offline dependencies'
            wheels.mkdir()
            expected = str(work / 'candidate with spaces-archives')
            destinations = []
            parent = types.ModuleType('setuptools')
            backend = types.ModuleType('setuptools.build_meta')

            def fake_sdist(destination):
                destinations.append(destination)
                sys.argv = ['-c', 'sdist', '--formats', 'gztar', '--dist-dir', 'scratch-output']

            backend.build_sdist = fake_sdist
            backend.build_wheel = destinations.append

            class BackendChecked(Exception):
                pass

            def run_child(command, **kwargs):
                if command[1:4] == ['-I', '-B', '-c']:
                    with patch.dict(sys.modules, {'setuptools': parent, 'setuptools.build_meta': backend}), \
                            patch.object(sys, 'argv', ['-c', *command[5:]]):
                        exec(command[4], {})
                    self.assertEqual(destinations, [expected, expected])
                    raise BackendChecked
                self.assertEqual(command[1:5], ['-I', '-B', '-m', 'pip'])

            with patch('venv.EnvBuilder.create'), patch.object(subprocess, 'run', side_effect=run_child):
                with self.assertRaises(BackendChecked):
                    release['verify'](candidate, wheels)

    def test_release_archives_exclude_legacy_weights(self):
        # Stage is the common source for both archives; the release gate additionally builds both
        # with this same-name sentinel present in its isolated build source.
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            source = root / "sentinel-source"
            staged = self.run_tool("stage", source)
            self.assertEqual(staged.returncode, 0, staged.stderr)
            legacy = source / "src/gamecrowds/data/idf-frozen.tsv"
            legacy.parent.mkdir(exist_ok=True)
            legacy.write_text("INVENTED sentinel", encoding="utf-8")
            output = root / "candidate"
            staged = subprocess.run(
                [sys.executable, "-I", "-B", str(source / "tools/release.py"), "stage", str(output)],
                capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(staged.returncode, 0, staged.stderr)
            self.assertEqual(list(output.rglob("idf-frozen.tsv")), [])
            self.assertEqual(legacy.read_text(encoding="utf-8"), "INVENTED sentinel")

            release = runpy.run_path(str(TOOL))
            wheel = root / "gamecrowds-0.1.0-py3-none-any.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                for name in release["FILES"]:
                    if name.startswith("src/"):
                        archive.writestr(name.removeprefix("src/"), "invented test entry")
                for name in ("METADATA", "WHEEL", "RECORD", "entry_points.txt", "top_level.txt",
                             "licenses/LICENSE", "licenses/NOTICE"):
                    archive.writestr(f"gamecrowds-0.1.0.dist-info/{name}", "invented test entry")
                archive.writestr("gamecrowds/data/idf-frozen.tsv", "INVENTED sentinel")
            with self.assertRaisesRegex(ValueError, "added .*idf-frozen.tsv"):
                release["check_archive"](wheel)

    def test_stage_materializes_the_dossier_oracle_and_refuses_tampering(self):
        with tempfile.TemporaryDirectory() as scratch:
            work = Path(scratch).resolve()
            candidate = work / "candidate"
            self.assertEqual(self.run_tool("stage", candidate).returncode, 0)
            expected = candidate / "tests/dossier-v1/expected.synthetic.json"
            self.assertTrue(expected.is_file(), "The stage did not include the dossier expectations")
            copied = expected.read_bytes()
            expected.write_bytes(copied + b" ")
            rejected = subprocess.run(
                [sys.executable, "-I", "-B", str(candidate / "tools/release.py"), "stage", str(work / "reject")],
                capture_output=True, text=True, timeout=20,
            )
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Dossier fixture hash mismatch", rejected.stderr)
            self.assertFalse((work / "reject").exists())
            rejected = self.run_tool("check", candidate)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Dossier fixture hash mismatch", rejected.stderr)
            expected.write_bytes(copied)
            self.assertEqual(self.run_tool("check", candidate).returncode, 0)

    def test_unapproved_dossier_fixture_origin_cannot_search_ancestors(self):
        release = runpy.run_path(str(TOOL))
        with tempfile.TemporaryDirectory() as scratch:
            work = Path(scratch).resolve()
            stage = work / "candidate"
            self.assertEqual(self.run_tool("stage", stage).returncode, 0)
            fixtures = stage / "tests/dossier-v1"
            canonical = work / "shared/dossier/v1"
            canonical.parent.mkdir(parents=True)
            self.assertTrue(fixtures.is_dir(), "The stage did not include the dossier fixtures")
            fixtures.rename(canonical)
            with self.assertRaisesRegex(ValueError, "Dossier fixtures require"):
                release['stage'](stage, work / "unexpected")
            self.assertFalse((work / "unexpected").exists())

    def test_stage_refuses_existing_or_traversing_destinations(self):
        with tempfile.TemporaryDirectory() as scratch:
            existing = Path(scratch).resolve() / "existing"
            existing.mkdir()
            marker = existing / "marker"
            marker.write_text("keep me", encoding="utf-8")
            refused = self.run_tool("stage", existing)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("already exists", refused.stderr)
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep me")
            traversal = self.run_tool("stage", existing / ".." / "other")
            self.assertNotEqual(traversal.returncode, 0)
            self.assertIn("must not contain", traversal.stderr)
            self.assertFalse((Path(scratch) / "other").exists())

    def test_stage_refuses_a_symlinked_parent(self):
        with tempfile.TemporaryDirectory() as scratch:
            parent = Path(scratch).resolve() / "real"
            parent.mkdir()
            link = Path(scratch).resolve() / "link"
            try:
                os.symlink(parent, link, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    self.skipTest("symlink creation is unavailable on this host")
                created = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                     "New-Item -ItemType Junction -Path $env:GAMECROWDS_TEST_LINK "
                     "-Target $env:GAMECROWDS_TEST_TARGET -ErrorAction Stop | Out-Null"],
                    env=dict(os.environ, GAMECROWDS_TEST_LINK=str(link), GAMECROWDS_TEST_TARGET=str(parent)),
                    capture_output=True, timeout=20,
                )
                self.assertEqual(created.returncode, 0, created.stderr)
            rejected = self.run_tool("stage", link / "candidate")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Linked path", rejected.stderr)
            self.assertFalse((parent / "candidate").exists())

    def test_check_refuses_values_in_the_environment_example(self):
        with tempfile.TemporaryDirectory() as scratch:
            output = Path(scratch).resolve() / "candidate"
            self.assertEqual(self.run_tool("stage", output).returncode, 0)
            (output / ".env.example").write_text("GAMECROWDS_HOME=fixture-value\n", encoding="utf-8")
            rejected = self.run_tool("check", output)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Expected blank", rejected.stderr)
            self.assertNotIn("fixture-value", rejected.stderr)

    def test_archive_checks_reject_special_members_and_unlisted_directories(self):
        release = runpy.run_path(str(TOOL))
        stem = 'gamecrowds-0.1.0'
        zip_names = [name.removeprefix('src/') for name in release['FILES'] if name.startswith('src/')]
        zip_names.extend(f'{stem}.dist-info/{name}' for name in (
            'METADATA', 'WHEEL', 'RECORD', 'entry_points.txt', 'top_level.txt', 'licenses/LICENSE', 'licenses/NOTICE',
        ))
        with tempfile.TemporaryDirectory() as scratch:
            wheel = Path(scratch) / f'{stem}-py3-none-any.whl'
            for mode, extra_dir in ((stat.S_IFLNK, None), (stat.S_IFIFO, None), (stat.S_IFREG, 'unlisted/')):
                with self.subTest(mode=mode, extra_dir=extra_dir):
                    with zipfile.ZipFile(wheel, 'w') as archive:
                        for name in zip_names:
                            member = zipfile.ZipInfo(name)
                            member.create_system = 3
                            member.external_attr = ((mode if name == zip_names[0] else stat.S_IFREG) | 0o644) << 16
                            archive.writestr(member, '')
                        if extra_dir:
                            archive.writestr(extra_dir, '')
                    with self.assertRaisesRegex(ValueError, 'archive'):
                        release['check_archive'](wheel)

            source = Path(scratch) / f'{stem}.tar.gz'
            tar_names = list(release['FILES']) + ['PKG-INFO', 'setup.cfg']
            tar_names.extend(f'src/gamecrowds.egg-info/{name}' for name in (
                'PKG-INFO', 'SOURCES.txt', 'dependency_links.txt', 'entry_points.txt', 'top_level.txt',
            ))
            fixture_data = {
                "tests/dossier-v1/" + name: payload
                for name, payload in release["read_dossier_fixtures"](ROOT).items()
            }

            def write_members(archive, corrupted=None):
                for name in tar_names:
                    member = tarfile.TarInfo(f'{stem}/{name}')
                    payload = fixture_data.get(name, b'')
                    if name == corrupted:
                        payload += b' '
                    member.size = len(payload)
                    archive.addfile(member, BytesIO(payload))

            with tarfile.open(source, 'w:gz') as archive:
                write_members(archive)
                extra = tarfile.TarInfo(f'{stem}/unlisted')
                extra.type = tarfile.DIRTYPE
                archive.addfile(extra)
            with self.assertRaisesRegex(ValueError, 'archive'):
                release['check_archive'](source)
            with tarfile.open(source, 'w:gz') as archive:
                for name in [stem, f'{stem}/src', f'{stem}/src/gamecrowds']:
                    entry = tarfile.TarInfo(name)
                    entry.type = tarfile.DIRTYPE
                    archive.addfile(entry)
                write_members(archive)
            release['check_archive'](source)
            with tarfile.open(source, 'w:gz') as archive:
                write_members(archive, corrupted="tests/dossier-v1/expected.synthetic.json")
            with self.assertRaisesRegex(ValueError, "Dossier fixture hash mismatch"):
                release['check_archive'](source)
            with zipfile.ZipFile(wheel, 'w') as archive:
                archive.writestr('gamecrowds/', '')
                for name in zip_names:
                    archive.writestr(name, '')
            release['check_archive'](wheel)
            with self.subTest(archive="wheel"):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    with zipfile.ZipFile(wheel, 'a') as archive:
                        archive.writestr('gamecrowds/', '')
                with self.assertRaisesRegex(ValueError, "Duplicate archive directory"):
                    release['check_archive'](wheel)

            with self.subTest(archive="source"):
                with tarfile.open(source, 'w:gz') as archive:
                    for _ in range(2):
                        folder = tarfile.TarInfo(stem)
                        folder.type = tarfile.DIRTYPE
                        archive.addfile(folder)
                    write_members(archive)
                with self.assertRaisesRegex(ValueError, "Duplicate archive directory"):
                    release['check_archive'](source)



if __name__ == "__main__":
    unittest.main()
