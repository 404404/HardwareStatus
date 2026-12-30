# Local qualification evidence

Logs are complete command outputs from successful local runs, with temporary
and workspace paths replaced by placeholders. Empty vet/build logs indicate
successful commands with no output. The Go race run used Go 1.27.5 and Zig
0.15.2 as the C compiler. Python used 3.14; Node used 22; Playwright 1.65.0
ran Chromium. No live endpoint was queried.

The baseline benchmark uses the maintenance source `d685ec52ec46dee75e996f25feeb48803eacf1fb`
with the shared benchmark added in a temporary copy. Candidate benchmark and
browser runs use synthetic data. Performance samples are local observations,
not release qualification. See [performance comparison](../PERFORMANCE_COMPARISON.md).
