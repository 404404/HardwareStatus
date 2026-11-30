"""Low-privilege host metric samplers shared by both Client implementations.

Disk I/O values are byte deltas accumulated across the configured sampling
interval. Linux totals use only top-level block devices: partitions are
excluded, and a device with a sysfs holder is omitted in favor of its upper
logical device (for example md/dm), avoiding member/array double counting.
"""

import os
import subprocess
import time


_SECTOR_BYTES = 512


def read_linux_diskstats_snapshot(
    diskstats_path="/proc/diskstats", sys_dev_block="/sys/dev/block"
):
    """Return {device: (read_bytes, write_bytes)} or None if untrustworthy."""
    try:
        with open(diskstats_path, "r") as diskstats_file:
            lines = diskstats_file.readlines()
    except OSError:
        return None
    if not lines:
        return None

    counters = {}
    for line in lines:
        fields = line.split()
        if len(fields) < 10:
            return None
        try:
            major, minor = int(fields[0]), int(fields[1])
            read_sectors, write_sectors = int(fields[5]), int(fields[9])
        except ValueError:
            return None
        if major < 0 or minor < 0 or read_sectors < 0 or write_sectors < 0:
            return None

        device = fields[2]
        sysfs_link = os.path.join(sys_dev_block, "{}:{}".format(major, minor))
        if not os.path.exists(sysfs_link):
            # The device may have disappeared between the proc and sysfs reads.
            continue
        sysfs_device = os.path.realpath(sysfs_link)
        if os.path.exists(os.path.join(sysfs_device, "partition")):
            continue
        try:
            holders = os.listdir(os.path.join(sysfs_device, "holders"))
        except OSError:
            return None
        if holders:
            continue
        counters[device] = (
            read_sectors * _SECTOR_BYTES,
            write_sectors * _SECTOR_BYTES,
        )

    return counters or None


def read_psutil_diskstats_snapshot(psutil_module):
    """Return the platform aggregate counters without enumerating processes."""
    try:
        counters = psutil_module.disk_io_counters()
        if counters is None:
            return None
        read_bytes = int(counters.read_bytes)
        write_bytes = int(counters.write_bytes)
        if read_bytes < 0 or write_bytes < 0:
            return None
        return {"system": (read_bytes, write_bytes)}
    except (AttributeError, OSError, TypeError, ValueError):
        return None


class DiskIOSampler(object):
    """Calculate per-interval byte deltas and recover from resets/hotplug."""

    def __init__(self, snapshot_reader):
        self.snapshot_reader = snapshot_reader
        self.previous = None

    def reset(self):
        self.previous = None

    def sample_once(self):
        try:
            current = self.snapshot_reader()
        except Exception:
            self.previous = None
            return None
        if not isinstance(current, dict) or not current:
            self.previous = None
            return None

        normalized = {}
        for device, values in current.items():
            if not isinstance(values, (tuple, list)) or len(values) != 2:
                self.previous = None
                return None
            read_bytes, write_bytes = values
            if (isinstance(read_bytes, bool) or not isinstance(read_bytes, int)
                    or isinstance(write_bytes, bool) or not isinstance(write_bytes, int)
                    or read_bytes < 0 or write_bytes < 0):
                self.previous = None
                return None
            normalized[str(device)] = (read_bytes, write_bytes)

        previous = self.previous
        self.previous = normalized
        if not previous:
            return None

        read_delta = 0
        write_delta = 0
        comparable_reads = 0
        comparable_writes = 0
        for device in set(previous).intersection(normalized):
            old_read, old_write = previous[device]
            new_read, new_write = normalized[device]
            if new_read >= old_read:
                read_delta += new_read - old_read
                comparable_reads += 1
            if new_write >= old_write:
                write_delta += new_write - old_write
                comparable_writes += 1
        if comparable_reads == 0 and comparable_writes == 0:
            return None
        return (
            read_delta if comparable_reads else None,
            write_delta if comparable_writes else None,
        )


def run_disk_io_sampler(sampler, output, interval_seconds, stop_event=None):
    """Sampling loop whose transient read failures do not kill its thread."""
    try:
        interval = max(1.0, float(interval_seconds))
    except (TypeError, ValueError):
        interval = 1.0
    while stop_event is None or not stop_event.is_set():
        try:
            sample = sampler.sample_once()
        except Exception:
            sampler.reset()
            sample = None
        if sample is None:
            output["read"] = None
            output["write"] = None
        else:
            output["read"], output["write"] = sample
        if stop_event is None:
            time.sleep(interval)
        elif stop_event.wait(interval):
            return


def add_optional_metrics(target, values):
    """Add known, non-negative integer observations; omit unknown metrics."""
    for name, value in values:
        if (isinstance(value, int) and not isinstance(value, bool) and value >= 0):
            target[name] = value


def add_disk_io_metrics(target, disk_io):
    add_optional_metrics(target, (
        ("io_read", disk_io.get("read")),
        ("io_write", disk_io.get("write")),
    ))


def count_socket_records(arguments):
    """Count ss records without a shell or per-process inspection."""
    try:
        output = subprocess.check_output(
            arguments, stderr=subprocess.DEVNULL, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return len(output.splitlines())


def read_linux_process_counts(proc_root="/proc", loadavg_path="/proc/loadavg"):
    """Return PID count and total task/thread count without opening PID files."""
    process_count = None
    thread_count = None
    try:
        with os.scandir(proc_root) as entries:
            process_count = sum(1 for entry in entries if entry.name.isdigit())
    except OSError:
        pass
    try:
        with open(loadavg_path, "r") as loadavg_file:
            fields = loadavg_file.read().split()
        running_total = fields[3].split("/", 1)
        if len(running_total) == 2 and running_total[1].isdigit():
            thread_count = int(running_total[1])
    except (IndexError, OSError, ValueError):
        pass
    return process_count, thread_count
