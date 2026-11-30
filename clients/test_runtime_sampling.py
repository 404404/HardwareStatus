import ast
import os
import tempfile
import unittest
from pathlib import Path

from runtime_sampling import (
    DiskIOSampler,
    add_disk_io_metrics,
    read_linux_diskstats_snapshot,
    read_linux_process_counts,
    run_disk_io_sampler,
)


CLIENT_DIR = Path(__file__).resolve().parent


class RuntimeSamplingTests(unittest.TestCase):
    def test_diskstats_use_logical_top_level_devices_and_512_byte_sectors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sys_block = root / "sys" / "dev" / "block"
            devices = root / "sys" / "devices" / "block"
            sys_block.mkdir(parents=True)

            sda = devices / "sda"
            md0 = devices / "md0"
            sda1 = sda / "sda1"
            for device in (sda, md0, sda1):
                (device / "holders").mkdir(parents=True)
            (sda1 / "partition").write_text("1\n", encoding="ascii")
            (sda / "holders" / "md0").symlink_to(md0)
            (sys_block / "8:0").symlink_to(sda)
            (sys_block / "8:1").symlink_to(sda1)
            (sys_block / "9:0").symlink_to(md0)
            diskstats = root / "diskstats"
            diskstats.write_text(
                "8 0 sda 1 0 100 0 2 0 200 0 0 0 0 0\n"
                "8 1 sda1 1 0 300 0 2 0 400 0 0 0 0 0\n"
                "9 0 md0 1 0 500 0 2 0 700 0 0 0 0 0\n",
                encoding="ascii",
            )

            self.assertEqual(
                read_linux_diskstats_snapshot(str(diskstats), str(sys_block)),
                {"md0": (500 * 512, 700 * 512)},
            )

    def test_empty_unavailable_and_malformed_diskstats_are_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sys_block = root / "sys" / "dev" / "block"
            sys_block.mkdir(parents=True)
            diskstats = root / "diskstats"
            diskstats.write_text("", encoding="ascii")
            self.assertIsNone(read_linux_diskstats_snapshot(str(diskstats), str(sys_block)))
            diskstats.write_text("not valid kernel data\n", encoding="ascii")
            self.assertIsNone(read_linux_diskstats_snapshot(str(diskstats), str(sys_block)))
            self.assertIsNone(
                read_linux_diskstats_snapshot(str(root / "missing"), str(sys_block))
            )

    def test_interval_byte_deltas_handle_hotplug_and_counter_reset(self):
        snapshots = iter([
            {"disk-a": (100, 200)},
            {"disk-a": (140, 260), "disk-b": (900, 1200)},
            {"disk-a": (5, 7), "disk-b": (930, 1250)},
            {"disk-b": (950, 1280)},
        ])
        sampler = DiskIOSampler(lambda: next(snapshots))
        self.assertIsNone(sampler.sample_once())  # initial sample is a baseline
        self.assertEqual(sampler.sample_once(), (40, 60))  # bytes, not bytes/sec
        self.assertEqual(sampler.sample_once(), (30, 50))  # reset disk-a omitted
        self.assertEqual(sampler.sample_once(), (20, 30))  # removed disk-a is harmless

    def test_read_error_rebaselines_instead_of_emitting_a_false_zero(self):
        snapshots = iter([OSError("temporarily unavailable"), {"disk": (10, 20)}, {"disk": (15, 29)}])

        def read_snapshot():
            value = next(snapshots)
            if isinstance(value, Exception):
                raise value
            return value

        sampler = DiskIOSampler(read_snapshot)
        self.assertIsNone(sampler.sample_once())
        self.assertIsNone(sampler.sample_once())
        self.assertEqual(sampler.sample_once(), (5, 9))

    def test_sampling_loop_survives_transient_errors_and_recovers(self):
        snapshots = iter([OSError("one read failed"), {"disk": (100, 200)}, {"disk": (130, 250)}])

        def read_snapshot():
            value = next(snapshots)
            if isinstance(value, Exception):
                raise value
            return value

        class StopAfterThreeWaits:
            def __init__(self):
                self.waits = 0

            def is_set(self):
                return self.waits >= 3

            def wait(self, _timeout):
                self.waits += 1
                return self.waits >= 3

        output = {"read": None, "write": None}
        run_disk_io_sampler(
            DiskIOSampler(read_snapshot), output, 1, StopAfterThreeWaits()
        )
        self.assertEqual(output, {"read": 30, "write": 50})

    def test_sampling_loop_waits_for_the_configured_interval(self):
        class StopAfterFirstWait:
            def __init__(self):
                self.timeouts = []

            def is_set(self):
                return False

            def wait(self, timeout):
                self.timeouts.append(timeout)
                return True

        stop = StopAfterFirstWait()
        run_disk_io_sampler(DiskIOSampler(lambda: {"disk": (10, 20)}), {}, 7.5, stop)
        self.assertEqual(stop.timeouts, [7.5])

    def test_process_and_thread_counts_use_proc_summary_without_pid_file_reads(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory) / "proc"
            proc.mkdir()
            (proc / "1").mkdir()
            (proc / "42").mkdir()
            (proc / "self").symlink_to("1")
            loadavg = Path(directory) / "loadavg"
            loadavg.write_text("0.00 0.01 0.05 2/17 100\n", encoding="ascii")
            self.assertEqual(
                read_linux_process_counts(str(proc), str(loadavg)), (2, 17)
            )

    def test_unknown_disk_io_is_omitted_but_observed_bytes_keep_wire_units(self):
        target = {"existing": 1}
        add_disk_io_metrics(target, {"read": None, "write": 1536})
        self.assertEqual(target, {"existing": 1, "io_write": 1536})

    def test_both_client_paths_have_no_per_pid_io_or_ps_counting(self):
        forbidden = ("process_iter", "io_counters", "/proc/{}/io", "ps -ef", "ps -eLf")
        for filename in ("client-psutil.py", "client-linux.py"):
            with self.subTest(client=filename):
                source = (CLIENT_DIR / filename).read_text(encoding="utf-8")
                tree = ast.parse(source)
                functions = {
                    node.name: ast.get_source_segment(source, node)
                    for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name in {"_disk_io", "tupd"}
                }
                self.assertEqual(set(functions), {"_disk_io", "tupd"})
                sampled_code = "\n".join(functions.values())
                for pattern in forbidden:
                    self.assertNotIn(pattern, sampled_code)
                self.assertGreaterEqual(source.count("add_disk_io_metrics("), 2)
                self.assertGreaterEqual(source.count("add_optional_metrics("), 2)


if __name__ == "__main__":
    unittest.main()
