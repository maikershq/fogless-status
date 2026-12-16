# Fogless Status Public Repository Rules

This repository (`maikershq/fogless-status`) is **PUBLIC**. It publishes only shallow checks of public Fogless
surfaces. Private Fogless application code, deployment infrastructure, billing and account data stay in
their own private repositories.

## Never commit here

- Server IPs, SSH aliases, hostnames, Coolify service IDs, Cloudflare ruleset IDs, TLS or proxy config,
  deployment scripts, or internal paths.
- API keys, cookies, `.env` files, account credentials, local machine paths, or any private Fogless data.
- Internal architecture or postmortems. Write only what the public checks do and where they run.

## Before pushing

1. `python3 -m unittest discover -s tests -v`
2. `node --check status.js`
3. Check that the page reads only public URLs and the repository contains no secrets or private hosts.
