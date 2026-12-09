# Routes v2

Routes v1 with the name of Den Hearth's combined addon added to the list of service names. Everything else —
the table's shape, the rule, the home check and install-URL matching — is routes-v1 unchanged, and this file does
not repeat it.

## 1. What changes

routes-v1 §1 lists the names `edge`, `scout`, `play`, `subs`, `atlas`, `reel`, `remux`. v2 adds:

- **`den`** — Den Hearth's combined install (`/den/<config>`), the addon that replaced the separate scout, subtitles
  and reel addons. Its entries are matched against install URLs exactly as routes-v1 §4 describes, and a
  deployment builds them from the same facts (routes-v1 §5), with `den` as the tailnet path and the public name.

A client still ignores a name it doesn't know, so a v1 client reading a table that names `den` behaves as before.

## 2. What does not change

- **The wire.** `GET /routes` still answers `"v": 1`: the table's shape is the same, and only the list of names a
  client may find in it grew. A client must not refuse a table for naming `den`, nor require it.
- **What a service can do.** A route says where a service answers, not what it offers. What an addon offers is
  declared in its manifest (capabilities-v1); a client that has placed an install on the `den` entries still reads
  the manifest it finds there before using any of Hearth's routes.
