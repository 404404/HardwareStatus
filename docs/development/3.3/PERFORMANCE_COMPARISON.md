# Performance comparison

Local synthetic measurements on Linux amd64, Intel i5-1235U. Results are indicative;
they are not production capacity or 24-hour stability qualification.

| Measurement | 3.2 maintenance baseline | 3.3 topology |
| --- | ---: | ---: |
| Snapshot + JSON median, 10 clients | 3.337 ms | 3.298 ms |
| Response size, same fixture | 71,999 bytes | 75,936 bytes |
| Allocated bytes per operation | 266,729 | 226,434 |
| Benchmark peak RSS | 19,344 KiB | 19,572 KiB¹ |
| 15-second benchmark peak RSS | 18,752 KiB | 18,992 KiB |
| Browser warm initial load median | 18 ms | 16.5 ms |
| Browser refresh median | 134.5 ms | 91 ms |
| Browser DOM nodes | 827 | 1,182 |
| Network sampler CPU, 3,000 synthetic samples | 0.089 s | 0.706 s |
| Sampler process RSS before / after | 16,884 / 16,884 KiB | 16,716 / 16,716 KiB |

¹ Candidate benchmark process also ran the no-topology case. Snapshot timings
use three single-CPU runs; the topology fixture adds 32 nodes. The response is
about 5.5% larger. The benchmark process is not a running Server RSS sample.
The longer process samples include Go startup and GC; they do not establish
long-term memory stability. Both tests are CPU-bound projection and encoding.

Browser measurements include Playwright interaction and two animation frames;
they are not pure rendering time. The first load was excluded from the warm
median. The unchanged-data refresh recorded zero mutations on the observed SVG
in both cases; initial drawing and resizes are separate. DOM grew about 43%
because topology adds cards and connectors. Raw samples are in `evidence/`.

The new sampler reads per-interface sysfs state rather than one proc file,
costing about 0.235 ms per sample versus 0.030 ms on synthetic files. Its
default one-second cadence makes this small in absolute CPU terms, but actual
sysfs costs depend on the host. This is sampler-only, not full Client CPU/RSS.
Full process and long duration measurements remain pending real qualification.
