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


def read_linux_network_snapshot(sys_net="/sys/class/net"):
    """Read physical NICs and bonds once; exclude virtual layers and bond slaves.

    A bridge's physical ports are counted, not the bridge. VLANs, tunnels,
    containers and loopback lack a hardware device and are excluded. An empty
    inventory or a partial read is unknown rather than a zero observation.
    """
    try:
        names = sorted(os.listdir(sys_net))
        bonds = {}
        for name in names:
            bond = os.path.join(sys_net, name, "bonding", "slaves")
            if os.path.isfile(bond):
                with open(bond, encoding="ascii") as handle:
                    slaves = handle.read().split()
                if slaves:
                    bonds[name] = slaves
        slaves = {slave for members in bonds.values() for slave in members}
        result = {}
        for name in names:
            path = os.path.join(sys_net, name)
            if name in slaves:
                continue
            physical = os.path.exists(os.path.join(path, "device"))
            if not physical and name not in bonds:
                continue
            if name == "lo":
                continue
            values = []
            for field in ("ifindex", "statistics/rx_bytes", "statistics/tx_bytes"):
                with open(os.path.join(path, field), encoding="ascii") as handle:
                    values.append(int(handle.read().strip()))
            if min(values) < 0 or values[0] == 0:
                return None
            result[(name, values[0])] = (values[1], values[2])
        return result or None
    except (OSError, ValueError):
        return None


class NetworkRateSampler:
    """Return byte/s only for comparable consecutive interface inventories."""
    def __init__(self, reader, clock=time.monotonic):
        self.reader = reader
        self.clock = clock
        self.previous = None

    @staticmethod
    def counter_delta(old, new):
        if new >= old:
            return new - old
        # Linux counters are 64 bit. Only accept a wrap near the boundary.
        limit = 1 << 64
        if limit - (1 << 32) <= old < limit and 0 <= new < (1 << 32):
            return limit - old + new
        return None

    def sample_once(self):
        try:
            current, now = self.reader(), self.clock()
        except (OSError, ValueError, TypeError):
            current, now = None, None
        if not isinstance(current, dict) or not current:
            self.previous = None
            return None
        if any(not isinstance(v, (tuple, list)) or len(v) != 2 or
               any(isinstance(n, bool) or not isinstance(n, int) or n < 0 or n >= 1 << 64
                   for n in v) for v in current.values()):
            self.previous = None
            return None
        previous, self.previous = self.previous, (now, dict(current))
        if previous is None:
            return None
        then, old = previous
        elapsed = now - then
        if not 0.05 <= elapsed <= 300 or old.keys() != current.keys():
            return None
        rx = tx = 0
        for key, (new_rx, new_tx) in current.items():
            old_rx, old_tx = old[key]
            drx = self.counter_delta(old_rx, new_rx)
            dtx = self.counter_delta(old_tx, new_tx)
            if drx is None or dtx is None:
                return None
            rx += drx
            tx += dtx
        return int(rx / elapsed), int(tx / elapsed)


def run_network_rate_sampler(sampler, output, interval_seconds):
    while True:
        sample = sampler.sample_once()
        output["rates"] = sample
        time.sleep(max(1, interval_seconds))
