#!/usr/bin/env python3
"""Record Linux process RSS and CPU while a compiled snapshot benchmark runs."""
import argparse
import json
import subprocess
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--binary', required=True)
    parser.add_argument('--benchmark', default='BenchmarkSnapshotStats')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    process = subprocess.Popen([args.binary, '-test.run=^$', '-test.bench=^'+args.benchmark+'$',
        '-test.benchtime=15s', '-test.cpu=1'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    samples = []
    start = time.monotonic()
    while process.poll() is None:
        try:
            status = Path(f'/proc/{process.pid}/status').read_text()
            rss = int(next(line.split()[1] for line in status.splitlines() if line.startswith('VmRSS:')))
            samples.append({'seconds': round(time.monotonic()-start, 2), 'rss_kib': rss})
        except (FileNotFoundError, ProcessLookupError, StopIteration):
            pass
        time.sleep(1)
    if process.returncode:
        raise SystemExit(process.returncode)
    Path(args.output).write_text(json.dumps(samples, indent=2)+'\n')


if __name__ == '__main__':
    main()
