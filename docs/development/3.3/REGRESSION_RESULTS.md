# Regression results

| Gate | Result |
| --- | --- |
| `go test ./...` | PASS |
| `go test -race ./...` | PASS, temporary Zig C toolchain |
| `go vet ./...`, `go build ./...` | PASS |
| Python client discovery | PASS, 441 tests |
| Python script discovery | PASS, 386 tests |
| Node app and topology tests | PASS, 6 tests |
| JavaScript syntax checks | PASS |
| Playwright topology qualification | PASS, 16 geometry scenarios |

Full output is retained in `evidence/`. Python tests emit existing deprecation
and resource warnings. Initial sandbox Go tests could not open local sockets;
the complete host run passed. The first race attempt lacked a C compiler;
the subsequent verified local toolchain run passed. These are local results;
the exact candidate's GitHub CI is tracked separately.
