# Compatibility matrix

| Combination | Evidence | Status |
| --- | --- | --- |
| 3.2 Physical / Virtual → 3.3 Server | Existing Device v2 ingestion, isolation and restoration tests | PASS synthetic regression |
| 3.2.1 / 3.2.2 clients → 3.3 Server | Backward-compatible optional fields; no live client pairing | PARTIAL |
| 3.3 Physical → 3.3 Server | Network sampler and projection tests | PASS synthetic regression |
| 3.3 Virtual → 3.3 Server | Existing Virtual isolation and new projection tests | PASS synthetic regression |
| 3.3 Client → 3.2 Server | New optional rates ignored by old decoder; no new identity or permissions | PARTIAL, no live pairing |
| Old Registry / persisted state | Existing migration and recovery tests | PASS synthetic regression |
| Empty / invalid topology | Legacy fallback, validation and browser tests | PASS |
| Keystone | Local export adapter and synthetic tests only | PARTIAL, source provenance unverified |

No real multi-site or long-duration qualification is implied. The 3.3 Server
does not grant new collector permissions through topology configuration.
