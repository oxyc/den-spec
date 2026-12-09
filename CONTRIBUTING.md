# Contributing to den-spec

The contributor guide for this repository is **[AGENTS.md](AGENTS.md)**: how to build and test, the conventions for
specifications, vectors and validators, and what a pull request needs. It is written for people and coding agents
alike.

The short version:

```sh
npm ci --prefix tools
node tools/playback-receipts-v2-size.mjs
python3 -B tools/run_contract_tests.py
```

These are what CI (`.github/workflows/contracts.yml`) runs. It also replays `vectors/library-v4.json` against a
pinned [den-core](https://github.com/oxyc/den-core) revision.

**A change to a format is a new version file, never an edit to a released one.** Clients and services already rely
on what `wire/<name>-vN.md` says; a change in behavior goes in `wire/<name>-v(N+1).md` with its own vectors and
validator. Fixing a typo or an unclear sentence in a released file is fine; changing what an implementation must do
is not.

Security problems go through [SECURITY.md](SECURITY.md), not an issue.
