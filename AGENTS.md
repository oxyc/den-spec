# Contributing to den-spec

den-spec holds the wire formats that Den's clients and services share: Markdown specifications in `wire/`, JSON
schemas in `schemas/`, and test vectors in `vectors/`. The Apple TV app, Den Web, den-edge and the other Den
services load the vectors in their own tests, so a change here changes what each of them must accept. `README.md`
lists every format with the command that regenerates or validates its vectors.

## Build and test

There is no build step. CI (`.github/workflows/contracts.yml`) runs:

```
npm ci --prefix tools
node tools/playback-receipts-v2-size.mjs
python3 -B tools/run_contract_tests.py
```

`run_contract_tests.py` runs every validator and its tests. To work on one format, run that format's validator
directly, for example `python3 tools/validate_profiles.py`; the README names the validator beside each format.
Needs Python 3 and Node 24.7 or later.

A second CI job replays `vectors/library-v4.json` against a pinned revision of
[den-core](https://github.com/oxyc/den-core) (`cargo test -p den-sync --test library_v4 den_spec_library_v4_vectors
-- --exact` with `DEN_SPEC_DIR` set to this checkout), so a library-v4 change has to agree with the reference
implementation.

## Conventions

- **A change to a released format is a new version file, never an edit.** Behavior that clients already rely on
  stays as written in `wire/<name>-vN.md`; the change goes in `wire/<name>-v(N+1).md` with its own vectors. Fixing a
  typo or an unclear sentence is fine. Changing what an implementation must do is not.
- **Vectors are generated where the README says so.** Most are written by a script in `tools/`
  (`node tools/<name>-vectors.mjs > vectors/<name>.json`); regenerate rather than hand-editing them, and commit the
  output with the change that caused it. A few are written by hand (for example `vectors/merge-v2.json`) or by den-core,
  and the README says which.
- **Frozen vectors stay frozen.** `vectors/store-v1.*` and the other superseded store fixtures exist so readers that
  still accept an old version have something to test against. Do not regenerate them.
- **Each spec has a validator.** A new format brings a `tools/validate_<name>.py` with a `tools/test_<name>.py`
  (`run_contract_tests.py` discovers `test_*.py` by filename), and is listed in the README with its regeneration and
  validation commands.
- **Specs are normative and testable.** State requirements precisely (what an implementation must accept, refuse and
  preserve) and back each with a vector case, so that two independent implementations can be held to the same file.

## Pull requests

- One format per PR where possible, with the spec, schema, vectors and validator changed together.
- Run `python3 -B tools/run_contract_tests.py` before pushing.
- Do not put real keys, tokens or personal data in vectors; they use fixed, published test inputs.
