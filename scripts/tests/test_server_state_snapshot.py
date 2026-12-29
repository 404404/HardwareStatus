import fcntl
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import stat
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
        return MODULE.create_snapshot(
            data_dirs, output, apply, proc_root=self.proc_root, lifecycle_frozen=apply
        )

    def restore_snapshot(self, archive, targets, digest, apply):
        return MODULE.restore_snapshot(
            archive, targets, digest, apply, proc_root=self.proc_root, lifecycle_frozen=apply
        )

    def add_unsupported_acl_to_archive(self, source_archive, destination_archive):
        name = MODULE.base64.b64encode(b"system.syno_acl_self").decode("ascii")
        value = MODULE.base64.b64encode(b"synthetic-dsm-acl").decode("ascii")
        with tarfile.open(source_archive, "r:gz") as source, tarfile.open(destination_archive, "w:gz") as target:
            for member in source.getmembers():
                payload = source.extractfile(member).read() if member.isfile() else None
                if member.name == MODULE.MANIFEST_NAME:
                    manifest = json.loads(payload)
                    record = next(item for item in manifest["entries"] if item["path"].endswith("stats.json"))
                    record["xattrs"].append({"name_b64": name, "value_b64": value})
                    payload = json.dumps(manifest, sort_keys=True, indent=2).encode() + b"\n"
                    member.size = len(payload)
                target.addfile(member, io.BytesIO(payload) if payload is not None else None)
        os.chmod(destination_archive, 0o600)
        return hashlib.sha256(destination_archive.read_bytes()).hexdigest()

    def add_server_process(
        self, proc_root, state_root, *, pid=424242, container_path="/app/data",
        host_root=False, unknown_state_path=False, file_mount_alias=False,
        btrfs=False, mount_id_override=None, raw_device_override=None, mount_root="/",
    ):
        process = proc_root / str(pid)
        rootfs = self.root / f"rootfs-{pid}"
        process.mkdir(parents=True)
        (process / "fd").mkdir()
        (process / "ns").mkdir()
        stat_fields = [b"S"] + [b"0"] * 18 + [str(pid).encode()]
        (process / "stat").write_bytes(str(pid).encode() + b" (hardwarestatus-server) " + b" ".join(stat_fields))
        (process / "comm").write_text("hardwarestatus-server", encoding="utf-8")
        (process / "exe").symlink_to("/usr/local/bin/hardwarestatus-server")
        (process / "ns/mnt").symlink_to("mnt:[4242]")
        if host_root:
            (process / "root").symlink_to("/", target_is_directory=True)
            state_dir = state_root
            files = [state_dir / "stats.json", state_dir / "state-v2.json", state_dir / "tokens-state-v1.json"]
            namespace_path = pathlib.PurePosixPath(str(state_dir))
            paths = [str(path) for path in files]
        else:
            (process / "root").symlink_to(rootfs, target_is_directory=True)
            rootfs.mkdir()
            if not unknown_state_path:
                alias = rootfs / container_path.lstrip("/")
                if file_mount_alias:
                    alias.mkdir(parents=True)
                    for filename in ("stats.json", "state-v2.json", "tokens-state-v1.json"):
                        os.link(state_root / filename, alias / filename)
                else:
                    alias.parent.mkdir(parents=True, exist_ok=True)
                    alias.symlink_to(state_root, target_is_directory=True)
            namespace_path = pathlib.PurePosixPath(container_path)
            paths = [
                f"{container_path}/stats.json",
                f"{container_path}/state-v2.json",
                f"{container_path}/tokens-state-v1.json",
            ]
        if not unknown_state_path:
            directory_fd = MODULE._open_namespace_directory(process / "root", namespace_path)
            try:
                directory_info = os.fstat(directory_fd)
                mount_id = mount_id_override or MODULE._fd_mount_id(directory_fd)
            finally:
                os.close(directory_fd)
            cooked_device = f"{os.major(directory_info.st_dev)}:{os.minor(directory_info.st_dev)}"
            raw_device = raw_device_override or cooked_device
            if btrfs and raw_device == cooked_device:
                raw_device = "0:32" if cooked_device != "0:32" else "0:33"
            filesystem = "btrfs" if btrfs else "ext4"
            mountinfo = f"{mount_id} {mount_id} {raw_device} {mount_root} / rw - {filesystem} /dev/test rw\n"
        else:
            mountinfo = "1 1 0:1 / / rw - overlay overlay rw\n"
        argv = [
            "hardwarestatus-server",
            f"--stats={paths[0]}",
            f"--state={paths[1]}",
            f"--tokens-state={paths[2]}",
        ]
        (process / "cmdline").write_bytes(b"\0".join(os.fsencode(value) for value in argv) + b"\0")
        (process / "environ").write_bytes(b"")
        (process / "mountinfo").write_text(mountinfo, encoding="utf-8")
        return process

    def tearDown(self):
        self.temp.cleanup()

    def test_dry_run_inventories_complete_state_without_writing_archive(self):
        result = self.create_snapshot([("data", self.data)], self.archive, False)
        self.assertEqual(result["consistency"], "non_consistent_metadata_only")
        self.assertFalse(result["data_consistent"])
        self.assertNotIn("device_count", result)
        self.assertNotIn("orphan_count", result)
        self.assertFalse(self.archive.exists())
        self.assertIn("state-v2.json~", [pathlib.PurePosixPath(item["path"]).name for item in result["entries"]])

    def test_active_writer_lock_allows_metadata_inventory_but_blocks_consistent_operations(self):
        lock_path = self.data / MODULE.LOCK_NAME
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            metadata = self.create_snapshot([("data", self.data)], self.archive, False)
            self.assertFalse(metadata["data_consistent"])
            with self.assertRaisesRegex(MODULE.SnapshotError, "active Server"):
                MODULE.consistent_inventory(
                    [("data", self.data)], proc_root=self.proc_root, lifecycle_frozen=True
                )
            with self.assertRaisesRegex(MODULE.SnapshotError, "active Server"):
                self.create_snapshot([("data", self.data)], self.archive, True)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_production_server_does_not_block_isolated_preview_snapshot_or_restore(self):
        production = self.root / "production-data"
        make_root(production)
        proc_root = self.root / "proc-production"
        proc_root.mkdir()
        self.add_server_process(proc_root, production)
        self.assertEqual(MODULE.active_server_processes([self.data], proc_root), [])
        inventory = MODULE.consistent_inventory(
            [("data", self.data)], proc_root=proc_root, lifecycle_frozen=True
        )
        self.assertTrue(inventory["data_consistent"])
        created = MODULE.create_snapshot(
            [("data", self.data)], self.archive, True, proc_root=proc_root, lifecycle_frozen=True
        )
        restore_parent = self.root / "isolated-restore"
        restore_parent.mkdir(mode=0o700)
        target = restore_parent / "preview-state"
        restored = MODULE.restore_snapshot(
            self.archive, [("data", target)], created["archive_sha256"], True,
            proc_root=proc_root, lifecycle_frozen=True,
        )
        self.assertEqual(restored["device_count"], 2)
        self.assertTrue((target / "state-v2.json").is_file())

    def test_target_server_and_shared_parent_are_rejected(self):
        proc_root = self.root / "proc-target"
        proc_root.mkdir()
        self.add_server_process(proc_root, self.data)
        self.assertTrue(MODULE.active_server_processes([self.data], proc_root))
        with self.assertRaisesRegex(MODULE.SnapshotError, "active HardwareStatus Server"):
            MODULE.create_snapshot(
                [("data", self.data)], self.archive, True, proc_root=proc_root, lifecycle_frozen=True
            )

        parent_state = self.root / "shared-parent-state"
        make_root(parent_state)
        nested_preview = parent_state / "preview"
        make_root(nested_preview)
        parent_proc = self.root / "proc-parent"
        parent_proc.mkdir()
        self.add_server_process(parent_proc, parent_state, pid=424243)
        self.assertTrue(MODULE.active_server_processes([nested_preview], parent_proc))

        target_parent = self.root / "target-parent"
        make_root(target_parent)
        nested_server_state = target_parent / "nested-server-state"
        make_root(nested_server_state)
        nested_proc = self.root / "proc-nested"
        nested_proc.mkdir()
        self.add_server_process(nested_proc, nested_server_state, pid=424244)
        self.assertTrue(MODULE.active_server_processes([target_parent], nested_proc))

    def test_container_path_alias_and_file_bind_alias_are_detected(self):
        for index, file_alias in enumerate((False, True)):
            with self.subTest(file_alias=file_alias):
                proc_root = self.root / f"proc-alias-{index}"
                proc_root.mkdir()
                self.add_server_process(
                    proc_root, self.data, pid=424250 + index,
                    container_path="/srv/mount/state", file_mount_alias=file_alias,
                )
                self.assertTrue(MODULE.active_server_processes([self.data], proc_root))

    def test_btrfs_raw_cooked_device_mismatch_is_accepted_only_with_matching_mount_id(self):
        proc_root = self.root / "proc-btrfs-cooked-device"
        proc_root.mkdir()
        process = self.add_server_process(proc_root, self.data, pid=424270, btrfs=True)
        entry = MODULE._parse_mountinfo((process / "mountinfo").read_text())[0]
        path_fd = MODULE._open_namespace_directory(process / "root", pathlib.PurePosixPath("/app/data"))
        try:
            path_stat = os.fstat(path_fd)
            self.assertNotEqual(entry.raw_device, (os.major(path_stat.st_dev), os.minor(path_stat.st_dev)))
            self.assertEqual(MODULE._fd_mount_id(path_fd), entry.mount_id)
        finally:
            os.close(path_fd)
        self.assertEqual(MODULE.active_server_processes([self.data], proc_root), [424270])

    def test_btrfs_device_mismatch_with_unmapped_mount_id_fails_closed(self):
        proc_root = self.root / "proc-btrfs-unmapped"
        proc_root.mkdir()
        self.add_server_process(
            proc_root, self.data, pid=424271, btrfs=True, mount_id_override=987654321
        )
        with self.assertRaisesRegex(MODULE.SnapshotError, "does not match a unique mountinfo entry"):
            MODULE.active_server_processes([self.data], proc_root)

    def test_btrfs_device_mismatch_with_inconsistent_mountpoint_stat_fails_closed(self):
        proc_root = self.root / "proc-btrfs-cooked-map-mismatch"
        proc_root.mkdir()
        self.add_server_process(proc_root, self.data, pid=424281, btrfs=True)
        original_fstat = os.fstat
        calls = 0

        def mismatched_mountpoint(fd):
            nonlocal calls
            calls += 1
            info = original_fstat(fd)
            if calls == 2:
                values = list(info)
                values[2] = info.st_dev + 1
                return os.stat_result(values)
            return info

        with patch.object(MODULE.os, "fstat", side_effect=mismatched_mountpoint):
            with self.assertRaisesRegex(MODULE.SnapshotError, "cooked device mapping"):
                MODULE.active_server_processes([self.data], proc_root)

    def test_fdinfo_mount_id_unavailable_fails_closed(self):
        proc_root = self.root / "proc-btrfs-no-fdinfo"
        proc_root.mkdir()
        self.add_server_process(proc_root, self.data, pid=424272, btrfs=True)
        with patch.object(MODULE, "_fd_mount_id", side_effect=MODULE.SnapshotError(
                "file-descriptor mount identity is unavailable or ambiguous")):
            with self.assertRaisesRegex(MODULE.SnapshotError, "mount identity"):
                MODULE.active_server_processes([self.data], proc_root)

    def test_non_btrfs_raw_device_mismatch_remains_rejected(self):
        proc_root = self.root / "proc-ext4-device-mismatch"
        proc_root.mkdir()
        self.add_server_process(
            proc_root, self.data, pid=424273, raw_device_override="0:32"
        )
        with self.assertRaisesRegex(MODULE.SnapshotError, "disagrees with mount namespace"):
            MODULE.active_server_processes([self.data], proc_root)

    def test_independent_directories_on_btrfs_mounts_do_not_conflict_by_device_alone(self):
        for index, (label, mount_root) in enumerate((
                ("same-subvolume-independent-dir", "/@"),
                ("different-subvolume", "/@snapshot-42"))):
            with self.subTest(subvolume_case=label):
                independent = self.root / f"{label}-{index}"
                make_root(independent)
                proc_root = self.root / f"proc-{label}-{index}"
                proc_root.mkdir()
                self.add_server_process(
                    proc_root, independent, pid=424274 + index,
                    btrfs=True, mount_root=mount_root,
                )
                self.assertEqual(MODULE.active_server_processes([self.data], proc_root), [])

    def test_different_mount_ids_do_not_hide_shared_state_object(self):
        proc_root = self.root / "proc-shared-btrfs-object"
        proc_root.mkdir()
        self.add_server_process(
            proc_root, self.data, pid=424276, mount_id_override=7001
        )
        self.add_server_process(
            proc_root, self.data, pid=424277, mount_id_override=7002
        )
        with patch.object(MODULE, "_fd_mount_id", side_effect=[7001, 7002]):
            self.assertEqual(MODULE.active_server_processes([self.data], proc_root), [424276, 424277])

    def test_mount_namespace_change_during_writer_scan_fails_closed(self):
        proc_root = self.root / "proc-mnt-namespace-race"
        proc_root.mkdir()
        process = self.add_server_process(proc_root, self.data, pid=424278)
        with patch.object(MODULE, "_process_mount_namespace", side_effect=["mnt:[4242]", "mnt:[4243]"]):
            with self.assertRaisesRegex(MODULE.SnapshotError, "namespace changed"):
                MODULE.active_server_processes([self.data], proc_root)

    def test_mountinfo_relationship_change_during_writer_scan_fails_closed(self):
        proc_root = self.root / "proc-mountinfo-race"
        proc_root.mkdir()
        process = self.add_server_process(proc_root, self.data, pid=424279)
        original = MODULE._process_mountinfo
        calls = 0

        def changed_mountinfo(item):
            nonlocal calls
            calls += 1
            current = original(item)
            return current if calls == 1 else current + "999 1 0:1 / /changed rw - ext4 /dev/other rw\n"

        with patch.object(MODULE, "_process_mountinfo", side_effect=changed_mountinfo):
            with self.assertRaisesRegex(MODULE.SnapshotError, "paths or mount namespace changed"):
                MODULE.active_server_processes([self.data], proc_root)

    def test_process_root_change_during_writer_scan_fails_closed(self):
        proc_root = self.root / "proc-root-race"
        proc_root.mkdir()
        self.add_server_process(proc_root, self.data, pid=424280)
        with patch.object(MODULE, "_process_root_identity", side_effect=[(1, 10), (1, 11)]):
            with self.assertRaisesRegex(MODULE.SnapshotError, "paths or mount namespace changed"):
                MODULE.active_server_processes([self.data], proc_root)

    def test_server_tree_scan_detects_hidden_mount_alias_and_fails_closed_on_walk_error(self):
        server_root = self.root / "server-data-tree"
        server_root.mkdir()
        mounted_target = server_root / "mounted-preview"
        make_root(mounted_target)
        target_objects = MODULE._collect_target_objects([mounted_target])
        self.assertTrue(MODULE._directory_tree_intersects(server_root, target_objects))

        def denied_walk(root, *, topdown, onerror, followlinks):
            onerror(PermissionError("synthetic inaccessible subtree"))
            return iter(())

        with patch.object(MODULE.os, "walk", side_effect=denied_walk):
            with self.assertRaisesRegex(MODULE.SnapshotError, "could not be completely inventoried"):
                MODULE._directory_tree_intersects(server_root, target_objects)

    def test_non_containerized_server_target_path_is_detected(self):
        proc_root = self.root / "proc-host-server"
        proc_root.mkdir()
        self.add_server_process(proc_root, self.data, host_root=True)
        self.assertTrue(MODULE.active_server_processes([self.data], proc_root))

    def test_unresolvable_server_path_fails_closed(self):
        proc_root = self.root / "proc-unknown"
        proc_root.mkdir()
        self.add_server_process(proc_root, self.data, unknown_state_path=True)
        with self.assertRaisesRegex(MODULE.SnapshotError, "cannot resolve Server state path"):
            MODULE.active_server_processes([self.data], proc_root)

    def test_lifecycle_freeze_is_required_for_consistent_read_write_operations(self):
        with self.assertRaisesRegex(MODULE.SnapshotError, "lifecycle freeze"):
            MODULE.create_snapshot([("data", self.data)], self.archive, True, proc_root=self.proc_root)
        self.assertFalse(self.archive.exists())
        with self.assertRaisesRegex(MODULE.SnapshotError, "lifecycle freeze"):
            MODULE.consistent_inventory([("data", self.data)], proc_root=self.proc_root)
        created = self.create_snapshot([("data", self.data)], self.archive, True)
        target_parent = self.root / "restore-without-freeze"
        target_parent.mkdir(mode=0o700)
        target = target_parent / "state"
        with self.assertRaisesRegex(MODULE.SnapshotError, "lifecycle freeze"):
            MODULE.restore_snapshot(
                self.archive, [("data", target)], created["archive_sha256"], True,
                proc_root=self.proc_root,
            )
        self.assertFalse(target.exists())

    def test_restore_refuses_writer_of_empty_target(self):
        created = self.create_snapshot([("data", self.data)], self.archive, True)
        target_parent = self.root / "restore-writer-parent"
        target_parent.mkdir(mode=0o700)
        target = target_parent / "state"
        target.mkdir(mode=0o700)
        proc_root = self.root / "proc-restore-writer"
        proc_root.mkdir()
        self.add_server_process(proc_root, target, pid=424260)
        with self.assertRaisesRegex(MODULE.SnapshotError, "active HardwareStatus Server"):
            MODULE.restore_snapshot(
                self.archive, [("data", target)], created["archive_sha256"], True,
                proc_root=proc_root, lifecycle_frozen=True,
            )
        self.assertEqual(list(target.iterdir()), [])

    def test_process_identity_change_during_scan_fails_closed(self):
        production = self.root / "production-data-identity-race"
        make_root(production)
        proc_root = self.root / "proc-identity-race"
        proc_root.mkdir()
        self.add_server_process(proc_root, production, pid=424261)
        with patch.object(MODULE, "_proc_start_time", side_effect=[b"11", b"12"]):
            with self.assertRaisesRegex(MODULE.SnapshotError, "identity changed"):
                MODULE.active_server_processes([self.data], proc_root)

    def test_server_persistence_path_resolution_matches_defaults_and_overrides(self):
        defaults = MODULE._server_state_paths([], {})
        self.assertEqual([str(path) for path in defaults], [
            "/app/data/stats.json", "/app/data/state-v2.json", "/app/data/tokens-state-v1.json"
        ])
        custom_stats = MODULE._server_state_paths(["server", "--stats=/srv/state/stats.json"], {})
        self.assertEqual(str(custom_stats[1]), "/srv/state/stats.json.state-v2")
        after_terminator = MODULE._server_state_paths(
            ["server", "--", "--stats=/ignored/stats.json"], {}
        )
        self.assertEqual(str(after_terminator[0]), "/app/data/stats.json")
        env_paths = MODULE._server_state_paths([], {
            "HARDWARESTATUS_STATS_PATH": "/data/stats.json",
            "HARDWARESTATUS_PERSISTENCE_PATH": "/data/device.json",
            "HARDWARESTATUS_TOKENS_STATE_PATH": "/data/tokens.json",
        })
        self.assertEqual([str(path) for path in env_paths], [
            "/data/stats.json", "/data/device.json", "/data/tokens.json"
        ])
        with self.assertRaisesRegex(MODULE.SnapshotError, "aliases conflict"):
            MODULE._server_state_paths([], {
                "HARDWARESTATUS_STATS_PATH": "/data/a.json", "STATS_PATH": "/data/b.json"
            })

    def test_writer_appearing_during_snapshot_window_aborts_publication(self):
        with patch.object(MODULE, "active_server_processes", side_effect=[[], [4242]]):
            with self.assertRaisesRegex(MODULE.SnapshotError, "active HardwareStatus Server"):
                MODULE.create_snapshot(
                    [("data", self.data)], self.archive, True,
                    proc_root=self.proc_root, lifecycle_frozen=True,
                )
        self.assertFalse(self.archive.exists())

    def test_metadata_inventory_is_not_a_consistent_snapshot(self):
        result = MODULE.metadata_inventory([("data", self.data)])
        self.assertEqual(result["consistency"], "non_consistent_metadata_only")
        self.assertFalse(result["data_consistent"])
        self.assertIn("not a snapshot", result["warning"])
        with self.assertRaisesRegex(MODULE.SnapshotError, "lifecycle freeze"):
            MODULE.consistent_inventory([("data", self.data)], proc_root=self.proc_root)
        consistent = MODULE.consistent_inventory(
            [("data", self.data)], proc_root=self.proc_root, lifecycle_frozen=True
        )
        self.assertTrue(consistent["data_consistent"])

    def test_metadata_inventory_never_validates_or_reads_state_payloads(self):
        (self.data / "stats.json").write_text("not valid JSON", encoding="utf-8")
        with patch.object(MODULE, "_validate_json_file", side_effect=AssertionError("payload read")) as validate:
            result = MODULE.metadata_inventory([("data", self.data)])
        validate.assert_not_called()
        self.assertFalse(result["data_consistent"])

    def test_consistent_inventory_cli_accepts_lifecycle_attestation(self):
        with patch("sys.argv", [
            "server_state_snapshot.py", "inventory", "--data-dir", f"data={self.data}",
            "--consistent", "--lifecycle-frozen",
        ]):
            args = MODULE.parse_args()
        self.assertTrue(args.consistent)
        self.assertTrue(args.lifecycle_frozen)

    @unittest.skipUnless(hasattr(os, "setxattr") and hasattr(os, "getxattr"), "xattrs unavailable")
    def test_snapshot_restore_preserves_ownership_modes_and_extended_attributes(self):
        source_file = self.data / "stats.json"
        try:
            os.setxattr(source_file, "user.hardwarestatus_test", b"synthetic-acl-adjacent")
            os.setxattr(self.data, "user.hardwarestatus_root_test", b"synthetic-root")
        except OSError as exc:
            self.skipTest(f"xattr support unavailable: {exc}")
        source_stat = source_file.stat()
        source_root_stat = self.data.stat()
        created = self.create_snapshot([("data", self.data)], self.archive, True)
        destination_parent = self.root / "xattr-restore"
        destination_parent.mkdir(mode=0o700)
        destination = destination_parent / "state"
        self.restore_snapshot(self.archive, [("data", destination)], created["archive_sha256"], True)
        restored_stat = (destination / "stats.json").stat()
        restored_root_stat = destination.stat()
        self.assertEqual((restored_stat.st_uid, restored_stat.st_gid), (source_stat.st_uid, source_stat.st_gid))
        self.assertEqual(stat.S_IMODE(restored_stat.st_mode), stat.S_IMODE(source_stat.st_mode))
        self.assertEqual((restored_root_stat.st_uid, restored_root_stat.st_gid), (source_root_stat.st_uid, source_root_stat.st_gid))
        self.assertEqual(os.getxattr(destination / "stats.json", "user.hardwarestatus_test"), b"synthetic-acl-adjacent")
        self.assertEqual(os.getxattr(destination, "user.hardwarestatus_root_test"), b"synthetic-root")

    def test_xattr_read_failure_fails_closed(self):
        with patch.object(MODULE.os, "listxattr", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(MODULE.SnapshotError, "ACL could not be completely read"):
                self.create_snapshot([("data", self.data)], self.archive, True)

    def test_source_with_unsupported_dsm_acl_is_rejected_before_archive_creation(self):
        original = MODULE.os.listxattr

        def listxattr(path, *, follow_symlinks=True):
            names = original(path, follow_symlinks=follow_symlinks)
            if pathlib.Path(path) == self.data:
                return [*names, "system.syno_acl_self"]
            return names

        with patch.object(MODULE.os, "listxattr", side_effect=listxattr):
            with self.assertRaisesRegex(MODULE.SnapshotError, "source state contains unsupported"):
                self.create_snapshot([("data", self.data)], self.archive, True)
        self.assertFalse(self.archive.exists())
        self.assertEqual(list(self.output_dir.iterdir()), [])

    def test_unsupported_acl_archive_is_rejected_before_any_restore_write(self):
        self.create_snapshot([("data", self.data)], self.archive, True)
        tampered = self.output_dir / "unsupported-acl.tar.gz"
        digest = self.add_unsupported_acl_to_archive(self.archive, tampered)
        parent = self.root / "unsupported-acl-restore"
        parent.mkdir(mode=0o700)
        target = parent / "state"
        target.mkdir(mode=0o700)
        before = (target.stat().st_mode, target.stat().st_uid, target.stat().st_gid, target.stat().st_mtime_ns)
        with self.assertRaisesRegex(MODULE.SnapshotError, "snapshot archive contains unsupported"):
            self.restore_snapshot(tampered, [("data", target)], digest, True)
        after = (target.stat().st_mode, target.stat().st_uid, target.stat().st_gid, target.stat().st_mtime_ns)
        self.assertEqual(after, before)
        self.assertEqual(list(target.iterdir()), [])

    def test_restore_rejects_unsupported_acl_on_parent_before_target_creation(self):
        created = self.create_snapshot([("data", self.data)], self.archive, True)
        parent = self.root / "acl-parent"
        parent.mkdir(mode=0o700)
        target = parent / "state"
        original = MODULE.os.listxattr

        def listxattr(path, *, follow_symlinks=True):
            names = original(path, follow_symlinks=follow_symlinks)
            if pathlib.Path(path) == parent:
                return [*names, "system.syno_acl_self"]
            return names

        with patch.object(MODULE.os, "listxattr", side_effect=listxattr):
            with self.assertRaisesRegex(MODULE.SnapshotError, "restore target parent contains unsupported"):
                self.restore_snapshot(self.archive, [("data", target)], created["archive_sha256"], True)
        self.assertFalse(target.exists())
        self.assertEqual(list(parent.iterdir()), [])

    def test_restore_rejects_unsupported_acl_on_empty_target_before_writes(self):
        created = self.create_snapshot([("data", self.data)], self.archive, True)
        parent = self.root / "acl-target-parent"
        parent.mkdir(mode=0o700)
        target = parent / "state"
        target.mkdir(mode=0o700)
        original = MODULE.os.listxattr

        def listxattr(path, *, follow_symlinks=True):
            names = original(path, follow_symlinks=follow_symlinks)
            if pathlib.Path(path) == target:
                return [*names, "system.posix_acl_default"]
            return names

        with patch.object(MODULE.os, "listxattr", side_effect=listxattr):
            with self.assertRaisesRegex(MODULE.SnapshotError, "restore target contains unsupported"):
                self.restore_snapshot(self.archive, [("data", target)], created["archive_sha256"], True)
        self.assertEqual(list(target.iterdir()), [])

    def test_metadata_inventory_identifies_unsupported_acl_xattr_names(self):
        original = MODULE.os.listxattr

        def listxattr(path, *, follow_symlinks=True):
            names = original(path, follow_symlinks=follow_symlinks)
            if pathlib.Path(path) == self.data:
                return [*names, "system.syno_acl_self"]
            return names

        with patch.object(MODULE.os, "listxattr", side_effect=listxattr):
            result = MODULE.metadata_inventory([("data", self.data)])
        self.assertEqual(result["dsm_acl_support"], "unsupported")
        self.assertEqual(result["unsupported_acl_metadata"], [
            {"path": "data/", "xattr_names": ["system.syno_acl_self"]}
        ])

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
        dry = self.restore_snapshot(self.archive, [("data", target)], created["archive_sha256"], False)
        self.assertEqual(dry["mode"], "dry-run")
        self.assertFalse(target.exists())
        restored = self.restore_snapshot(self.archive, [("data", target)], created["archive_sha256"], True)
        self.assertEqual(restored["owner_restored"], True)
        self.assertTrue(restored["extended_attributes_verified"])
        self.assertEqual(restored["dsm_acl_field_qualification"], "unsupported")
        self.assertFalse(restored["unsupported_acl_metadata_present"])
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
        self.restore_snapshot(self.archive, [("data", restored)], created["archive_sha256"], True)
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
            self.create_snapshot([("data", self.data)], self.archive, True)
        make_root(self.root / "other")
        (self.root / "other" / "stats.json").write_text(json.dumps({"servers": [], "admin_token": "synthetic"}), encoding="utf-8")
        with self.assertRaisesRegex(MODULE.SnapshotError, "secret-like"):
            self.create_snapshot([("data", self.root / "other")], self.archive, True)

    def test_symlink_special_files_and_nonempty_restore_targets_are_rejected(self):
        target = self.root / "outside"
        target.write_text("keep", encoding="utf-8")
        (self.data / "linked.json").symlink_to(target)
        with self.assertRaisesRegex(MODULE.SnapshotError, "symbolic link"):
            self.create_snapshot([("data", self.data)], self.archive, True)
        (self.data / "linked.json").unlink()
        result = self.create_snapshot([("data", self.data)], self.archive, True)
        destination = self.root / "nonempty"
        destination.mkdir()
        (destination / "keep").write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(MODULE.SnapshotError, "refusing overwrite"):
                self.restore_snapshot(self.archive, [("data", destination)], result["archive_sha256"], True)

    def test_archive_member_path_traversal_is_rejected(self):
        for name in ("../outside", "/etc/passwd", "data//state.json", "data/a/../b", "data\\state.json", None):
            with self.subTest(name=name), self.assertRaises(MODULE.SnapshotError):
                MODULE._safe_archive_path(name)

    def test_device_state_file_argument_requires_safe_labeled_relative_path(self):
        self.assertEqual(
            MODULE.parse_device_state_file("data=custom/state.corrupt~"),
            "data/data/custom/state.corrupt~",
        )
        for value in ("missing-label", "invalid.label=state", "data=../outside", "data=/absolute"):
            with self.subTest(value=value), self.assertRaises(MODULE.argparse.ArgumentTypeError):
                MODULE.parse_device_state_file(value)

    def test_snapshot_requires_primary_device_v2_file_not_only_stats_or_backup(self):
        records = [
            {"path": "data/data/stats.json", "type": "file"},
            {"path": "data/data/state-v2.json~", "type": "file"},
        ]
        content = {
            "data/data/stats.json": b'{"servers": []}',
            "data/data/state-v2.json~": json.dumps(state_fixture()).encode(),
        }
        with self.assertRaisesRegex(MODULE.SnapshotError, "Device v2 identity and replay state"):
            MODULE._validate_required_state(records, content)

    def test_custom_device_v2_persistence_filename_is_validated_and_restored(self):
        state_path = self.data / "state-v2.json"
        backup_path = self.data / "state-v2.json~"
        custom_state_path = self.data / "stats.json.state-v2"
        custom_backup_path = self.data / "stats.json.state-v2~"
        state_path.rename(custom_state_path)
        backup_path.rename(custom_backup_path)

        inventory = MODULE.consistent_inventory(
            [("data", self.data)], proc_root=self.proc_root, lifecycle_frozen=True
        )
        self.assertEqual(inventory["device_count"], 2)
        self.assertEqual(inventory["orphan_count"], 1)

        created = self.create_snapshot([("data", self.data)], self.archive, True)
        self.assertEqual(created["device_count"], 2)
        self.assertEqual(created["orphan_count"], 1)
        report, content = MODULE.verify_snapshot(self.archive, created["archive_sha256"])
        self.assertEqual(report["device_count"], 2)
        self.assertEqual(report["orphan_count"], 1)
        self.assertIn("data/data/stats.json.state-v2", content)

        destination_parent = self.root / "custom-state-restore"
        destination_parent.mkdir(mode=0o700)
        destination = destination_parent / "data"
        restored = MODULE.restore_snapshot(
            self.archive, [("data", destination)], created["archive_sha256"], True,
            proc_root=self.proc_root, lifecycle_frozen=True,
        )
        self.assertEqual(restored["device_count"], 2)
        self.assertEqual(restored["orphan_count"], 1)
        self.assertEqual(
            json.loads((destination / "stats.json.state-v2").read_text())["version"], 2
        )

    def test_custom_device_v2_filename_does_not_bypass_envelope_validation(self):
        state_path = self.data / "state-v2.json"
        custom_state_path = self.data / "configured-device-state"
        state_path.rename(custom_state_path)
        custom_state_path.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(MODULE.SnapshotError, "Device v2 identity and replay state"):
            self.create_snapshot([("data", self.data)], self.archive, True)

    def test_custom_marker_like_device_state_path_requires_and_records_explicit_identity(self):
        state_path = self.data / "state-v2.json"
        backup_path = self.data / "state-v2.json~"
        custom_state_path = self.data / "device-state.corrupt~"
        custom_backup_path = self.data / "device-state.corrupt~~"
        state_path.rename(custom_state_path)
        backup_path.rename(custom_backup_path)
        expected_state_path = "data/data/device-state.corrupt~"

        with self.assertRaisesRegex(MODULE.SnapshotError, "ambiguous state selection"):
            MODULE.consistent_inventory(
                [("data", self.data)], proc_root=self.proc_root, lifecycle_frozen=True
            )

        inventory = MODULE.consistent_inventory(
            [("data", self.data)], proc_root=self.proc_root, lifecycle_frozen=True,
            device_state_path=expected_state_path,
        )
        self.assertEqual(inventory["device_count"], 2)
        created = MODULE.create_snapshot(
            [("data", self.data)], self.archive, True, proc_root=self.proc_root,
            lifecycle_frozen=True, device_state_path=expected_state_path,
        )
        report, content = MODULE.verify_snapshot(self.archive, created["archive_sha256"])
        self.assertEqual(report["device_count"], 2)
        self.assertEqual(report["manifest"]["device_v2_state_file"], expected_state_path)
        self.assertIn(expected_state_path, content)

        destination_parent = self.root / "marker-state-restore"
        destination_parent.mkdir(mode=0o700)
        destination = destination_parent / "data"
        restored = MODULE.restore_snapshot(
            self.archive, [("data", destination)], created["archive_sha256"], True,
            proc_root=self.proc_root, lifecycle_frozen=True,
        )
        self.assertEqual(restored["device_count"], 2)
        self.assertEqual(json.loads((destination / custom_state_path.name).read_text())["version"], 2)

    def test_custom_device_state_basename_does_not_trigger_other_state_validators(self):
        for index, basename in enumerate(("stats.json", "tokens-state-v1.json")):
            with self.subTest(basename=basename), tempfile.TemporaryDirectory() as temporary:
                data = pathlib.Path(temporary) / "data"
                make_root(data)
                custom_dir = data / "custom"
                custom_dir.mkdir(mode=0o700)
                (data / "state-v2.json").rename(custom_dir / basename)
                (data / "state-v2.json~").rename(custom_dir / (basename + "~"))
                expected_path = f"data/data/custom/{basename}"
                archive = self.output_dir / f"custom-basename-{index}.tar.gz"

                created = MODULE.create_snapshot(
                    [("data", data)], archive, True, proc_root=self.proc_root,
                    lifecycle_frozen=True, device_state_path=expected_path,
                )
                report, _ = MODULE.verify_snapshot(archive, created["archive_sha256"])
                self.assertEqual(report["device_count"], 2)
                self.assertEqual(report["manifest"]["device_v2_state_file"], expected_path)

    def test_reserved_stats_filename_cannot_be_auto_detected_as_device_state(self):
        for include_stats_contract in (False, True):
            with self.subTest(include_stats_contract=include_stats_contract), tempfile.TemporaryDirectory() as temporary:
                data = pathlib.Path(temporary) / "data"
                make_root(data)
                (data / "state-v2.json").unlink()
                (data / "state-v2.json~").unlink()
                document = {
                    "version": 2,
                    "devices": [],
                    "orphaned_devices": [],
                }
                if include_stats_contract:
                    document["servers"] = []
                (data / "stats.json").write_text(json.dumps(document), encoding="utf-8")
                archive = self.output_dir / f"reserved-stats-{include_stats_contract}.tar.gz"

                expected_message = (
                    "stats.json does not contain a servers array"
                    if not include_stats_contract
                    else "noncanonical Device v2 state filename"
                )
                with self.assertRaisesRegex(MODULE.SnapshotError, expected_message):
                    MODULE.create_snapshot(
                        [("data", data)], archive, True, proc_root=self.proc_root,
                        lifecycle_frozen=True,
                    )

    def test_multiple_device_v2_state_files_are_rejected_as_ambiguous(self):
        custom_state_path = self.data / "configured-device-state"
        custom_state_path.write_bytes((self.data / "state-v2.json").read_bytes())
        custom_state_path.chmod(0o600)
        with self.assertRaisesRegex(MODULE.SnapshotError, "multiple Device v2 persistence files"):
            self.create_snapshot([("data", self.data)], self.archive, True)

    def test_process_visibility_failure_refuses_to_assert_no_writer(self):
        proc_root = self.root / "proc-fixture"
        process = proc_root / "12345"
        (process / "fd").mkdir(parents=True)
        (process / "stat").write_bytes(b"12345 (other) S " + b"0 " * 18 + b"12345")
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
        (second_root / "state-v2.json").unlink()
        (second_root / "state-v2.json~").unlink()
        multi_archive = self.output_dir / "multi-root.tar.gz"
        multi_result = self.create_snapshot(
            [("data", self.data), ("tokens", second_root)], multi_archive, True
        )
        restore_parent = self.root / "safe-restore-parent"
        restore_parent.mkdir(mode=0o700)
        common = restore_parent / "restored"
        with self.assertRaisesRegex(MODULE.SnapshotError, "must not share"):
            self.restore_snapshot(
                multi_archive,
                [("data", common), ("tokens", common)],
                multi_result["archive_sha256"],
                False,
            )
        with self.assertRaisesRegex(MODULE.SnapshotError, "must not overlap"):
            self.restore_snapshot(
                multi_archive,
                [("data", common), ("tokens", common / "nested")],
                multi_result["archive_sha256"],
                False,
            )

    def test_device_v2_state_is_required_even_if_stats_exist(self):
        (self.data / "state-v2.json").unlink()
        (self.data / "state-v2.json~").unlink()
        with self.assertRaisesRegex(MODULE.SnapshotError, "Device v2 identity and replay state"):
            self.create_snapshot([("data", self.data)], self.archive, True)

    def test_snapshot_refuses_private_key_or_token_material_and_unsafe_root_mode(self):
        (self.data / "extra.json").write_text(json.dumps({"nested": {"reporter_token": "synthetic"}}))
        os.chmod(self.data / "extra.json", 0o600)
        with self.assertRaisesRegex(MODULE.SnapshotError, "secret-like"):
            self.create_snapshot([("data", self.data)], self.archive, True)
        (self.data / "extra.json").unlink()
        marker = b"-----BEGIN " + b"PRIVATE KEY-----"
        (self.data / "quarantined.corrupt").write_bytes(marker)
        os.chmod(self.data / "quarantined.corrupt", 0o600)
        with self.assertRaisesRegex(MODULE.SnapshotError, "secret-like"):
            self.create_snapshot([("data", self.data)], self.archive, True)
        (self.data / "quarantined.corrupt").unlink()
        os.chmod(self.data, 0o770)
        with self.assertRaisesRegex(MODULE.SnapshotError, "state data root"):
            self.create_snapshot([("data", self.data)], self.archive, True)

    def test_second_inventory_catches_legacy_writer_mutation(self):
        original = MODULE.scan_roots
        calls = 0

        def mutate_between_scans(data_dirs, *, retain_content=True, device_state_path=None):
            nonlocal calls
            calls += 1
            result = original(
                data_dirs, retain_content=retain_content, device_state_path=device_state_path
            )
            if calls == 1:
                (self.data / "stats.json").write_text(json.dumps({"servers": [{"name": "new"}]}))
            return result

        with patch.object(MODULE, "scan_roots", side_effect=mutate_between_scans):
            with self.assertRaisesRegex(MODULE.SnapshotError, "consistency snapshot window"):
                self.create_snapshot([("data", self.data)], self.archive, True)



class NilOrphanedDevicesTests(unittest.TestCase):
    def test_go_nil_orphan_slice_is_valid_but_missing_or_malformed_is_rejected(self):
        document = state_fixture(device_count=1, orphan_count=0)
        document["orphaned_devices"] = None
        self.assertTrue(MODULE._is_device_v2_state_document(document))
        MODULE._validate_json_file("state-v2.json", json.dumps(document).encode(), allow_selected_device_v2=True)
        for invalid in ("invalid", {}, 0):
            document["orphaned_devices"] = invalid
            self.assertFalse(MODULE._is_device_v2_state_document(document))
            with self.assertRaises(MODULE.SnapshotError):
                MODULE._validate_json_file("state-v2.json", json.dumps(document).encode(), allow_selected_device_v2=True)
        del document["orphaned_devices"]
        self.assertFalse(MODULE._is_device_v2_state_document(document))
        with self.assertRaises(MODULE.SnapshotError):
            MODULE._validate_json_file("state-v2.json", json.dumps(document).encode(), allow_selected_device_v2=True)

    def test_nil_orphans_do_not_bypass_secret_checks(self):
        document = state_fixture(device_count=1, orphan_count=0)
        document["orphaned_devices"] = None
        document["devices"][0]["password"] = "synthetic-test-value"
        with self.assertRaises(MODULE.SnapshotError):
            MODULE._validate_json_file("state-v2.json", json.dumps(document).encode(), allow_selected_device_v2=True)


if __name__ == "__main__":
    unittest.main()
