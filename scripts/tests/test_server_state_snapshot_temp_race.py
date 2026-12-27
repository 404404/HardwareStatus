"""Regression tests for live, unrelated Server temporary-file races."""
import importlib.util
import os
import pathlib
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "server_state_snapshot.py"
SPEC = importlib.util.spec_from_file_location("snapshot_temp_race", SCRIPT)
snapshot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(snapshot)


class TemporaryRaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = pathlib.Path(self.tmp.name)
        self.root = self.base / "server"
        self.root.mkdir()
        self.temp = self.root / (".hermesstatus-state-" + "a" * 32 + ".tmp")

    def race(self, target_objects, *, alias=False):
        target = self.base / "target"
        target.write_bytes(b"fixture")
        if alias:
            os.link(target, self.temp)
        else:
            self.temp.write_bytes(b"temporary")
        ready, done = threading.Event(), threading.Event()
        original = os.lstat
        errors = []

        def writer():
            if not ready.wait(5):
                errors.append("scanner never reached temporary entry")
                done.set()
                return
            try:
                os.replace(self.temp, self.root / "state-v2.json")
            except OSError as exc:
                errors.append(type(exc).__name__)
            finally:
                done.set()

        def lstat(path, *args, **kwargs):
            if pathlib.Path(path) == self.temp and not ready.is_set():
                ready.set()
                if not done.wait(5):
                    raise AssertionError("writer timed out")
            return original(path, *args, **kwargs)

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            with patch.object(snapshot.os, "lstat", side_effect=lstat):
                result = snapshot._directory_tree_intersects(self.root, target_objects)
        finally:
            ready.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        return result

    def test_atomic_replace_rewalks_complete_tree(self):
        self.assertFalse(self.race(set()))
        self.assertTrue((self.root / "state-v2.json").is_file())

    def test_alias_after_atomic_replace_is_detected(self):
        target = self.base / "target"
        target.write_bytes(b"fixture")
        # race() writes the existing file in place before creating the hard link.
        info = target.stat()
        self.assertTrue(self.race({(info.st_dev, info.st_ino)}, alias=True))

    def test_unknown_missing_entry_fails_closed(self):
        path = self.root / "unexpected"
        path.write_bytes(b"fixture")
        original = os.lstat

        def missing(p, *args, **kwargs):
            if pathlib.Path(p) == path:
                raise FileNotFoundError(2, "fixture")
            return original(p, *args, **kwargs)

        with patch.object(snapshot.os, "lstat", side_effect=missing):
            with self.assertRaisesRegex(snapshot.SnapshotError, "operation=lstat"):
                snapshot._directory_tree_intersects(self.root, set())

    def test_permission_error_never_retried(self):
        self.temp.write_bytes(b"fixture")
        original = os.lstat
        calls = []

        def denied(p, *args, **kwargs):
            if pathlib.Path(p) == self.temp:
                calls.append(p)
                raise PermissionError(13, "fixture")
            return original(p, *args, **kwargs)

        with patch.object(snapshot.os, "lstat", side_effect=denied):
            with self.assertRaisesRegex(snapshot.SnapshotError, "errno=13"):
                snapshot._directory_tree_intersects(self.root, set())
        self.assertEqual(len(calls), 1)

    def test_persistent_missing_temporary_fails_after_bounded_retries(self):
        self.temp.write_bytes(b"fixture")
        original = os.lstat
        calls = []

        def missing(p, *args, **kwargs):
            if pathlib.Path(p) == self.temp:
                calls.append(p)
                raise FileNotFoundError(2, "fixture")
            return original(p, *args, **kwargs)

        with patch.object(snapshot.os, "lstat", side_effect=missing):
            with self.assertRaisesRegex(snapshot.SnapshotError, "operation=lstat"):
                snapshot._directory_tree_intersects(self.root, set())
        self.assertEqual(len(calls), 4)

    def test_root_replaced_during_retry_fails_closed(self):
        self.temp.write_bytes(b"fixture")
        original = os.lstat
        moved = self.base / "old-server"
        changed = False

        def replaced(p, *args, **kwargs):
            nonlocal changed
            if pathlib.Path(p) == self.temp and not changed:
                changed = True
                self.root.rename(moved)
                self.root.mkdir()
            return original(p, *args, **kwargs)

        with patch.object(snapshot.os, "lstat", side_effect=replaced):
            with self.assertRaisesRegex(snapshot.SnapshotError, "identity changed"):
                snapshot._directory_tree_intersects(self.root, set())

    def test_unresolved_symlink_is_rejected_even_with_temp_name(self):
        self.temp.symlink_to(self.base / "missing")
        with self.assertRaisesRegex(snapshot.SnapshotError, "symbolic-link"):
            snapshot._directory_tree_intersects(self.root, set())


    def test_preflight_and_legacy_temporary_patterns(self):
        for name in (".hermesstatus-preflight-" + "b" * 32 + ".tmp",
                     ".serverstatus-123456789.tmp",
                     ".hardwarestatus-stats-preflight-123456789.tmp"):
            with self.subTest(name=name):
                self.temp = self.root / name
                self.assertFalse(self.race(set()))


if __name__ == "__main__":
    unittest.main()
