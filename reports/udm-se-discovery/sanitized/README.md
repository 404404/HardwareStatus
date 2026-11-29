# UDM-SE sanitized live evidence

These are local, sanitized projections of live read-only UDM-SE/controller
observations from 2026-11-29. They are not synthetic. Device/site IDs, IPs,
MACs, hostnames, names, serials, credentials, and controller secrets are either
omitted or consistently replaced by pseudonymous references. Raw originals are
kept separately under the mode-0700 `private-20261129T130956Z` directory and
must never be committed.

Each fixture names its source and capture time/window. The Integration API
detail and Legacy `stat/device` port arrays preserve their original array
ordering and explicit `idx`/`port_idx`; array position is not the port number.
The RPS six-port fixture is one response snapshot. It does not combine values
from later polls. The related device refs are stable pseudonyms across files.

Only raw observations and explicitly labeled same-response sums are included.
No AC fault, fan physical count, eMMC block device, or HDD installation is
inferred from missing fields or zero-valued channels.
