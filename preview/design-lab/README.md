# UI Design Lab

The approved Dashboard design is frozen. See [UI freeze and rollback](UI_FREEZE.md) for the final control styling and verification results.

This preview uses synthetic data and the existing background storage API. It does not connect to collectors or production services. Every material shares the same Classic card structure, fixture and detail routes.

## Run locally

Build the server from `server/` with the project's Go toolchain, then start the preview from the repository root:

```sh
cd server
 go build -o /tmp/hardwarestatus-lab-backend .
cd ..
python3 preview/design-lab/serve.py \
  --web-dir "$PWD/web" \
  --fixture "$PWD/preview/design-lab/synthetic-global.json" \
  --state-dir /tmp/hardwarestatus-design-lab-state \
  --backend /tmp/hardwarestatus-lab-backend \
  --bind 127.0.0.1 --port 24135
```

Use a fresh state directory with mode 0700. The preview generates a separate administrative token there. Use the token only in the preview background dialog; never put it in a URL or commit it. All preview data is synthetic. The server accepts loopback and the four lab subnets defined in `serve.py`; other source addresses are rejected. Binding to a LAN address makes the preview reachable only where routing and host firewall rules already permit it.

Choose a design and view using `?design=classic|homelab|glass|fusion|liquid-glass|neutral-glass|refractive-glass|optical-glass|web-liquid-glass&view=cards|topology`. The legacy Liquid Glass supports `material=subtle|balanced|crystal`. The design panel exposes synthetic scenarios and comparison backdrops. Use `scene=optics-grid` to inspect edge displacement or `scene=lightfield` for the original light-field image. Shared uploaded backgrounds take priority. Use `python3 -m unittest discover -s preview/design-lab` for the preview safety tests, `node --test web/js/*.test.js` for frontend tests and `go test ./...` from `server/` for Go tests.

All designs use the Classic card structure, geometry, typography and content. The optional light-field background is original and can be regenerated with Pillow by running `python3 preview/design-lab/generate-liquid-background.py`. The comparison grid is an original SVG.

The Background dialog contains the product material setting with Auto, Classic and Liquid Glass. A preview link can specify `mode=auto|classic|liquid` without changing the saved preference. Auto selects shared WebGL when the capability probe passes. Known software rendering, a slow probe or a low-power device selects Classic. Without a WebGL context, Auto uses neutral CSS glass when supported. Explicit Liquid Glass can also use the SVG edge displacement fallback. Neutral Glass is the CSS baseline, Refractive Glass applies SVG displacement to a separate edge sample, and Optical Glass explicitly allows a shared WebGL context for testing. Text and controls remain in HTML. Rendering is scheduled on changes, scrolling and resizing, with no continuous animation loop. Reduced transparency, increased contrast and forced colors select Classic. Reduced motion avoids WebGL. CSS support and GPU availability vary by browser.

The background is stored in the selected state directory and shared by browsers using the same preview address. The preview owns its backend process and stops it on shutdown. Use a different port and state directory for a second instance.
