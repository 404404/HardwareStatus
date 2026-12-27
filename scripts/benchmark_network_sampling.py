#!/usr/bin/env python3
"""Compare the 3.2 network scan and 3.3 sampler on synthetic Linux files."""
import argparse
import json
import resource
import tempfile
import time
from pathlib import Path

from clients.runtime_sampling import NetworkRateSampler, read_linux_network_snapshot


def rss_kib():
    with open('/proc/self/status', encoding='ascii') as f:
        return int(next(line.split()[1] for line in f if line.startswith('VmRSS:')))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=('legacy', 'topology'), required=True)
    parser.add_argument('--iterations', type=int, default=3000)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        net = root/'net'
        net.mkdir()
        names = ['eth0', 'eth1', 'eth2', 'eth3', 'bond0', 'lo', 'veth0', 'docker0']
        for i, name in enumerate(names, 1):
            path = net/name
            (path/'statistics').mkdir(parents=True)
            (path/'ifindex').write_text(str(i))
            (path/'statistics/rx_bytes').write_text(str(i*1000))
            (path/'statistics/tx_bytes').write_text(str(i*2000))
            if name.startswith('eth'):
                (path/'device').mkdir()
        (net/'bond0/bonding').mkdir()
        (net/'bond0/bonding/slaves').write_text('eth2 eth3')
        proc = root/'dev'
        proc.write_text('Inter-| Receive | Transmit\n face |bytes |bytes\n' + ''.join(
            f'{name}: {i*1000} 0 0 0 0 0 0 0 {i*2000} 0 0 0 0 0 0 0\n'
            for i, name in enumerate(names, 1)))
        sampler = NetworkRateSampler(lambda: read_linux_network_snapshot(str(net)))
        def legacy():
            rx = tx = 0
            with proc.open() as f:
                for line in f.readlines()[2:]:
                    name, values = line.split(':', 1)
                    if any(x in name for x in ('lo', 'tun', 'docker', 'veth', 'br-', 'vmbr', 'vnet', 'kube')):
                        continue
                    fields = values.split()
                    rx += int(fields[0])
                    tx += int(fields[8])
            return rx, tx, time.time()
        operation = legacy if args.mode == 'legacy' else sampler.sample_once
        operation()
        before = rss_kib()
        cpu, start = time.process_time(), time.perf_counter()
        for _ in range(args.iterations):
            operation()
        elapsed, cpu = time.perf_counter()-start, time.process_time()-cpu
        print(json.dumps({'mode': args.mode, 'iterations': args.iterations, 'elapsed_s': elapsed,
            'cpu_s': cpu, 'rss_before_kib': before, 'rss_after_kib': rss_kib(),
            'max_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}, indent=2))


if __name__ == '__main__':
    main()
