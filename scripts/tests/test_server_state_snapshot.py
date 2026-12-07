import fcntl
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import tarfile
import unittest
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/server_state_snapshot.py"
SPEC = importlib.util.spec_from_file_location("server_state_snapshot", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def state_fixture(device_count=2, orphan_count=1):
    return {
        "version": 2,
        "generated_at": "2026-12-07T00:00:00Z",
        "devices": [
            {"device_id": f"node-{index}", "last_accepted_generation": 1,
             "last_seen": None, "collected_at": None, "protocol_mode": "device_v2",
             "status_at_snapshot": "offline", "runtime_observations": {}, "domains": {}}
            for index in range(device_count)
        ],
        "orphaned_devices": [
            {"orphan_id": f"orphan-{index}", "device_id": None,
             "reason": "corrupt_entry", "source_version": 2, "snapshot": {}}
            for index in range(orphan_count)
        ],
    }


def make_root(root, *, corrupt_backup=False):
    root.mkdir(mode=0o700)
    (root / "stats.json").write_text(json.dumps({"servers": []}), encoding="utf-8")
    (root / "state-v2.json").write_text(json.dumps(state_fixture()), encoding="utf-8")
    (root / "state-v2.json~").write_text(
        "not-json" if corrupt_backup else json.dumps(state_fixture()), encoding="utf-8"
    )
    (root / "tokens-state-v1.json").write_text(json.dumps({
        "schema_version": 1, "account_key": "account-hash-123",
        "collector": {"status": "stale"},
        "last_good_snapshot": {"summary": {"total_tokens": 123456, "estimated_cost_usd": 1.25}},
    }), encoding="utf-8")
    os.chmod(root / "stats.json", 0o600)
    os.chmod(root / "state-v2.json", 0o600)
    os.chmod(root / "state-v2.json~", 0o600)
    os.chmod(root / "tokens-state-v1.json", 0o600)
    (root / "tokens-state-v1.json~").write_text(json.dumps({
        "schema_version": 1, "account_key": "account-hash-123",
        "collector": {"status": "stale"},
        "last_good_snapshot": {"summary": {"total_tokens": 123456, "estimated_cost_usd": 1.25}},
    }), encoding="utf-8")
    os.chmod(root / "tokens-state-v1.json~", 0o600)


class ServerStateSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.data = self.root / "data"
        make_root(self.data)
        self.proc_root = self.root / "proc"
        self.proc_root.mkdir(mode=0o700)
        self.output_dir = self.root / "private"
        self.output_dir.mkdir(mode=0o700)
        self.archive = self.output_dir / "server-state.tar.gz"

    def create_snapshot(self, data_dirs, output, apply):
        return MODULE.create_snapshot(data_dirs, output, apply, proc_root=self.proc_root)

    def tearDown(self):
        self.temp.cleanup()

    def test_dry_run_inventories_complete_state_without_writing_archive(self):
        result = self.create_snapshot([("data", self.data)], self.archive, False)
        self.assertEqual(result["device_count"], 2)
        self.assertEqual(result["orphan_count"], 1)
        self.assertFalse(self.archive.exists())
        self.assertIn("state-v2.json~", [pathlib.PurePosixPath(item["path"]).name for item in MODULE.scan_roots([("data", self.data)])[0]])

    def test_active_writer_lock_refuses_inventory_and_create(self):
        lock_path = self.data / MODULE.LOCK_NAME
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(MODULE.SnapshotError, "active Server"):
                self.create_snapshot([("data", self.data)], self.archive, False)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_create_verify_and_restore_preserve_data_identity(self):
        created = self.create_snapshot([("data", self.data)], self.archive, True)
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        report, contents = MODULE.verify_snapshot(self.archive, created["archive_sha256"])
        self.assertEqual(report["device_count"], 2)
        self.assertEqual(report["orphan_count"], 1)
        self.assertIn("data/data/state-v2.json~", contents)
        for entry in report["manifest"]["entries"]:
            self.assertIn("mode", entry)
            self.assertIn("uid", entry)
            self.assertIn("gid", entry)
        target_parent = self.root / "restore-parent"
        target_parent.mkdir(mode=0o700)
        target = target_parent / "restored"
        dry = MODULE.restore_snapshot(self.archive, [("data", target)], created["archive_sha256"], False)
        self.assertEqual(dry["mode"], "dry-run")
        self.assertFalse(target.exists())
        restored = MODULE.restore_snapshot(self.archive, [("data", target)], created["archive_sha256"], True)
        self.assertEqual(restored["owner_restored"], False)
        self.assertEqual(json.loads((target / "state-v2.json").read_text())["orphaned_devices"], state_fixture()["orphaned_devices"])
        self.assertEqual(
            (target / "tokens-state-v1.json").read_bytes(),
            (self.data / "tokens-state-v1.json").read_bytes(),
        )
        restored_tokens = json.loads((target / "tokens-state-v1.json").read_text())
        self.assertEqual(restored_tokens["collector"]["status"], "stale")
        self.assertEqual(restored_tokens["last_good_snapshot"]["summary"]["total_tokens"], 123456)
        self.assertEqual(
            (target / "tokens-state-v1.json~").read_bytes(),
            (self.data / "tokens-state-v1.json~").read_bytes(),
        )

    def test_snapshot_round_trip_retains_revocation_markers_and_corrupt_evidence(self):
        marker = self.data / "tokens-state-v1.json.revoked-account-123"
        marker.write_text(json.dumps({"schema_version": 1, "account_key": "account-123",
                                      "collector": {"status": "unavailable"},
                                      "last_good_snapshot": None}), encoding="utf-8")
        corrupt = self.data / "tokens-state-v1.json.corrupt"
        corrupt.write_bytes(b"{redacted-invalid-json")
        os.chmod(marker, 0o600)
        os.chmod(corrupt, 0o600)
        created = self.create_snapshot([("data", self.data)], self.archive, True)
        parent = self.root / "round-trip"
        parent.mkdir(mode=0o700)
        restored = parent / "state"
        MODULE.restore_snapshot(self.archive, [("data", restored)], created["archive_sha256"], True)
        second_archive = self.output_dir / "server-state-roundtrip.tar.gz"
        second = self.create_snapshot([("data", restored)], second_archive, True)
        first_report, first_contents = MODULE.verify_snapshot(self.archive)
        second_report, second_contents = MODULE.verify_snapshot(second_archive)
        self.assertEqual(set(first_contents), set(second_contents))
        self.assertEqual(first_contents, second_contents)
        self.assertEqual(first_report["device_count"], second_report["device_count"])
        self.assertEqual(first_report["orphan_count"], second_report["orphan_count"])
        self.assertEqual(
            first_report["manifest"]["root_metadata"],
            second_report["manifest"]["root_metadata"],
        )
        self.assertEqual(
            first_report["manifest"]["entries"],
            second_report["manifest"]["entries"],
        )
        self.assertEqual(created["archive_sha256"], first_report["archive_sha256"])
        self.assertEqual(second["archive_sha256"], second_report["archive_sha256"])

    def test_wrong_digest_tamper_and_public_archive_permissions_fail(self):
        result = self.create_snapshot([("data", self.data)], self.archive, True)
        with self.assertRaisesRegex(MODULE.SnapshotError, "SHA256"):
            MODULE.verify_snapshot(self.archive, "0" * 64)
        os.chmod(self.archive, 0o644)
        with self.assertRaisesRegex(MODULE.SnapshotError, "owner-only"):
            MODULE.verify_snapshot(self.archive, result["archive_sha256"])

    def test_archive_content_tampering_fails_even_with_recomputed_outer_digest(self):
        self.create_snapshot([("data", self.data)], self.archive, True)
        tampered = self.output_dir / "tampered.tar.gz"
        with tarfile.open(self.archive, "r:gz") as source, tarfile.open(tampered, "w:gz") as target:
            for member in source.getmembers():
                payload = source.extractfile(member).read() if member.isfile() else None
                if member.name == "data/data/state-v2.json":
                    state = json.loads(payload)
                    state["devices"][0]["device_id"] = "node-x"
                    payload = json.dumps(state).encode()
                    member.size = len(payload)
                target.addfile(member, io.BytesIO(payload) if payload is not None else None)
        os.chmod(tampered, 0o600)
        digest = hashlib.sha256(tampered.read_bytes()).hexdigest()
        with self.assertRaisesRegex(MODULE.SnapshotError, "digest does not match"):
            MODULE.verify_snapshot(tampered, digest)

    def test_corrupt_live_state_incomplete_and_secret_material_fail_closed(self):
        (self.data / "state-v2.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(MODULE.SnapshotError, "persistence envelope"):
            self.create_snapshot([("data", self.data)], self.archive, False)
        make_root(self.root / "other")
        (self.root / "other" / "stats.json").write_text(json.dumps({"servers": [], "admin_token": "synthetic"}), encoding="utf-8")
        with self.assertRaisesRegex(MODULE.SnapshotError, "secret-like"):
            self.create_snapshot([("data", self.root / "other")], self.archive, False)

    def test_symlink_special_files_and_nonempty_restore_targets_are_rejected(self):
        target = self.root / "outside"
        target.write_text("keep", encoding="utf-8")
        (self.data / "linked.json").symlink_to(target)
        with self.assertRaisesRegex(MODULE.SnapshotError, "symlink"):
            self.create_snapshot([("data", self.data)], self.archive, False)
        (self.data / "linked.json").unlink()
        result = self.create_snapshot([("data", self.data)], self.archive, True)
        destination = self.root / "nonempty"
        destination.mkdir()
        (destination / "keep").write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(MODULE.SnapshotError, "refusing overwrite"):
            MODULE.restore_snapshot(self.archive, [("data", destination)], result["archive_sha256"], True)

    def test_archive_member_path_traversal_is_rejected(self):
        for name in ("../outside", "/etc/passwd", "data//state.json", "data/a/../b", "data\\state.json", None):
            with self.subTest(name=name), self.assertRaises(MODULE.SnapshotError):
                MODULE._safe_archive_path(name)

    def test_snapshot_requires_primary_device_v2_file_not_only_stats_or_backup(self):
        records = [
            {"path": "data/data/stats.json", "type": "file"},
            {"path": "data/data/state-v2.json~", "type": "file"},
        ]
        with self.assertRaisesRegex(MODULE.SnapshotError, "Device v2 identity and replay state"):
            MODULE._validate_required_state(records)

    def test_process_visibility_failure_refuses_to_assert_no_writer(self):
        proc_root = self.root / "proc-fixture"
        process = proc_root / "12345"
        (process / "fd").mkdir(parents=True)
        (process / "cmdline").write_bytes(b"/usr/bin/other\0")
        (process / "comm").write_text("other", encoding="utf-8")
        original_read_bytes = pathlib.Path.read_bytes

        def denied(path):
            if path == process / "cmdline":
                raise PermissionError("synthetic permission denial")
            return original_read_bytes(path)

        with patch.object(pathlib.Path, "read_bytes", autospec=True, side_effect=denied):
            with self.assertRaisesRegex(MODULE.SnapshotError, "cannot inspect a process"):
                MODULE.active_server_processes([self.data], proc_root)

    def test_restore_rejects_duplicate_or_overlapping_data_roots(self):
        second_root = self.root / "second-data"
        make_root(second_root)
        multi_archive = self.output_dir / "multi-root.tar.gz"
        multi_result = self.create_snapshot(
            [("data", self.data), ("tokens", second_root)], multi_archive, True
        )
        restore_parent = self.root / "safe-restore-parent"
        restore_parent.mkdir(mode=0o700)
        common = restore_parent / "restored"
        with self.assertRaisesRegex(MODULE.SnapshotError, "must not share"):
            MODULE.restore_snapshot(
                multi_archive,
                [("data", common), ("tokens", common)],
                multi_result["archive_sha256"],
                False,
            )
        with self.assertRaisesRegex(MODULE.SnapshotError, "must not overlap"):
            MODULE.restore_snapshot(
                multi_archive,
                [("data", common), ("tokens", common / "nested")],
                multi_result["archive_sha256"],
                False,
            )

    def test_device_v2_state_is_required_even_if_stats_exist(self):
        (self.data / "state-v2.json").unlink()
        (self.data / "state-v2.json~").unlink()
        with self.assertRaisesRegex(MODULE.SnapshotError, "Device v2 identity and replay state"):
            self.create_snapshot([("data", self.data)], self.archive, False)

    def test_snapshot_refuses_private_key_or_token_material_and_unsafe_root_mode(self):
        (self.data / "extra.json").write_text(json.dumps({"nested": {"reporter_token": "synthetic"}}))
        os.chmod(self.data / "extra.json", 0o600)
        with self.assertRaisesRegex(MODULE.SnapshotError, "secret-like"):
            self.create_snapshot([("data", self.data)], self.archive, False)
        (self.data / "extra.json").unlink()
        marker = b"-----BEGIN " + b"PRIVATE KEY-----"
        (self.data / "quarantined.corrupt").write_bytes(marker)
        os.chmod(self.data / "quarantined.corrupt", 0o600)
        with self.assertRaisesRegex(MODULE.SnapshotError, "secret-like"):
            self.create_snapshot([("data", self.data)], self.archive, False)
        (self.data / "quarantined.corrupt").unlink()
        os.chmod(self.data, 0o770)
        with self.assertRaisesRegex(MODULE.SnapshotError, "state data root"):
            self.create_snapshot([("data", self.data)], self.archive, False)

    def test_second_inventory_catches_legacy_writer_mutation(self):
        original = MODULE.scan_roots
        calls = 0

        def mutate_between_scans(data_dirs, *, retain_content=True):
            nonlocal calls
            calls += 1
            result = original(data_dirs, retain_content=retain_content)
            if calls == 1:
                (self.data / "stats.json").write_text(json.dumps({"servers": [{"name": "new"}]}))
            return result

        with patch.object(MODULE, "scan_roots", side_effect=mutate_between_scans):
            with self.assertRaisesRegex(MODULE.SnapshotError, "consistency snapshot window"):
                self.create_snapshot([("data", self.data)], self.archive, False)


if __name__ == "__main__":
    unittest.main()
