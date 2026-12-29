# UI Design Lab

This preview uses synthetic data and the existing background storage API. It does not connect to collectors or production services. Classic, HomeLab, Glass and Fusion share the same fixture and detail routes.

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

Choose a design and view using `?design=classic|homelab|glass|fusion&view=cards|topology`. The design panel also exposes synthetic scenarios. Use `python3 -m unittest discover -s preview/design-lab` for the preview safety tests, `node --test web/js/*.test.js` for frontend tests and `go test ./...` from `server/` for Go tests.

The background is stored in the selected state directory and shared by browsers using the same preview address. The preview owns its backend process and stops it on shutdown. Use a different port and state directory for a second instance.
