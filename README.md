# Fogless Status

Public service status for Fogless: [maikershq.github.io/fogless-status](https://maikershq.github.io/fogless-status/).

The page is independent of Fogless's servers. A GitHub Actions workflow probes Fogless from GitHub's
runners every five minutes, builds `status.json`, and publishes the site through GitHub Pages. It never
uses an account, a token or a private surface: every check is a request a visitor can make.

## What is checked

| Check | Request | Pass condition |
| --- | --- | --- |
| Website | `GET https://fogless.xyz/` | HTTP 2xx |
| API health | `GET https://fogless.xyz/api/health` | HTTP 2xx and JSON `{"ok": true}` |
| Sync dashboard | `GET https://fogless.xyz/sync` | HTTP 2xx |
| MCP endpoint | `POST https://fogless.xyz/mcp` with an `initialize` request | HTTP 2xx and a JSON-RPC `result` |

These are shallow public checks: they do not sign in, read a wallet, submit a transaction, or prove that
every feature works. Each result stores the HTTP status, latency and a short failure reason. The page
shows the current result and the last 24 hours in 30-minute windows.

## How it runs

- `monitor.py` runs from GitHub's Ubuntu runners with Python 3.12. It fetches the previously published
  `status.json` (with a cache-busting query), probes the four surfaces, appends one observation, drops
  history older than 24 hours, and writes the artifact's `status.json`.
- The scheduled workflow tests the monitor, deploys the page as a Pages artifact, and runs at most one
  deployment at a time. `index.html`, `status.css` and `status.js` are copied beside the data.
- Pages serves the new artifact. `status.js` reads `status.json` with `no-store` and redraws the board.
  If the feed is older than 20 minutes, the page says the status is delayed instead of calling old
  results current.
- If the previously published status cannot be read, the run keeps the new check and starts its history
  again. GitHub can delay scheduled jobs, so the checked time is always shown.
- A daily heartbeat commit in `.github/heartbeat` keeps GitHub from disabling the schedule after 60 days
  without repository activity. The commit is made as `github-actions[bot]`.

## Run it locally

```sh
python3 -m unittest discover -s tests -v
python3 monitor.py --out _site/status.json
cp index.html status.css status.js .nojekyll _site/
python3 -m http.server 8080 -d _site
```

Set `FOGLESS_STATUS_URL=https://maikershq.github.io/fogless-status/status.json` to read the published
history while probing; otherwise a local run starts a fresh history.

## Files

- `index.html`, `status.css`, `status.js`: the static page. No external scripts, fonts or trackers.
- `monitor.py`, `tests/test_monitor.py`: probes, 24-hour history and their host-less tests.
- `.github/workflows/monitor.yml`: schedule, tests and Pages deployment.

## Limits

This detects the public route and shallow endpoint failures. It cannot see a single feature's data
quality, an internal service that is down while the public pages still answer, or an authenticated
action such as a payment. GitHub's schedule can be delayed and the page's data can be up to a few
minutes old. See [issues](https://github.com/maikershq/fogless-status/issues) for coverage requests.
