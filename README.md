# den-spec

Den is a film and series app for Apple TV, iPhone, iPad, the browser and smart TVs. It is a client for your own
Stremio-compatible sources: Den ships no content and no sources, and plays only from the addons you configure.
**den-spec is the contract between Den's parts**: Markdown specifications, JSON schemas and test vectors that every
client and service loads in its own tests.

| Repository | What it is |
|---|---|
| [den-edge](https://github.com/oxyc/den-edge) | Den Web (browser and smart-TV app) and the relay that syncs a household's encrypted library |
| [den-hearth](https://github.com/oxyc/den-hearth) | the self-hosted media node: streams from your addons, trailers, subtitles, remux |
| [den-atlas](https://github.com/oxyc/den-atlas) | the dataset addon: search, browse rows and "more like this" |
| [den-dataset](https://github.com/oxyc/den-dataset) | builds the discovery dataset den-atlas serves |
| [den-core](https://github.com/oxyc/den-core) | the shared library and sync rules, in Rust, for the Apple apps and Den Web |
| **den-spec** (this one) | the wire formats and test vectors the others are held to |
| [den-mcp](https://github.com/oxyc/den-mcp) | the MCP server that lets an assistant search Den and, with consent, queue library changes |

To work on it, see [CONTRIBUTING.md](CONTRIBUTING.md); to report a flaw in a format, [SECURITY.md](SECURITY.md).

## Formats

The wire formats Den's clients share, with the test vectors that keep them in step. The Apple TV app, Den Web
([den-edge](https://github.com/oxyc/den-edge)'s web app) and den-edge each load the vectors in their own
tests, so a client that drifts from the spec fails its build rather than corrupting a library.

- [`wire/library-v2.md`](wire/library-v2.md): the library in den-edge's record log. Keys, row encryption,
  records, clock stamps, merge rules, versioning.
- [`vectors/library-v2.json`](vectors/library-v2.json): key derivations and sealed rows for a fixed key.
  Generated: `swift tools/vectors.swift > vectors/library-v2.json` (macOS, CryptoKit).
- [`vectors/merge-v2.json`](vectors/merge-v2.json): merge and clock cases, written by hand.
- [`wire/pairing-v1.md`](wire/pairing-v1.md): how a device joins a library — CPace over ristretto255 on a
  short code, relayed by den-edge, which learns no secret.
- [`vectors/pairing-v1.json`](vectors/pairing-v1.json): the CPace draft's ristretto255 vectors and a whole
  pairing for fixed inputs. Generated: `npm ci --prefix tools && node tools/pairing-vectors.mjs >
  vectors/pairing-v1.json`.
- [`wire/inbox-v1.md`](wire/inbox-v1.md): a paired device's messages to its TV, sealed under its link key.
- [`vectors/inbox-v1.json`](vectors/inbox-v1.json): sealed messages for pairing's fixed link key. Generated:
  `node tools/inbox-vectors.mjs > vectors/inbox-v1.json`.
- [`wire/wake-controller-v1.md`](wire/wake-controller-v1.md): the public queue identifiers and authenticated,
  bounded outbound long poll a household controller uses to wake and launch a TV without receiving sealed plays or
  claiming playback.
- [`vectors/wake-controller-v1.json`](vectors/wake-controller-v1.json): the household inbox wake-id and existing
  assistant-lane derivations. Generated: `node tools/wake-controller-vectors.mjs >
  vectors/wake-controller-v1.json`; validate with `python3 tools/validate_wake_controller.py`.
- [`wire/play-results-v1.md`](wire/play-results-v1.md): what a TV says back about a Play on TV request — preparing,
  playing, or why not — sealed under a key derived from the request's own id, stored opaque by den-edge.
- [`vectors/play-results-v1.json`](vectors/play-results-v1.json): one id's address and key and a sealed result of each
  state. Generated: `node tools/play-results-vectors.mjs > vectors/play-results-v1.json`; validate with
  `python3 tools/validate_play_results.py`.
- [`vectors/library-v4.json`](vectors/library-v4.json): den-core's authoritative library operation and merge cases,
  generated and semantically replayed by `crates/den-sync/tests/library_v4.rs` in den-core. This repository's
  required contracts job validates the generated file's framing and watchlist-removal requests with
  `python3 tools/validate_library_vectors.py`, then checks out a pinned den-core revision and replays every answer
  against the exact proposed den-spec revision.
- [`vectors/library-v4-moves.json`](vectors/library-v4-moves.json): moving a library to another key
  (library-v4 §12) — rows sealed under one fixed key, and what the other holds after the move. Generated:
  `node tools/move-vectors.mjs > vectors/library-v4-moves.json`.
- [`vectors/library-v4-downloads.json`](vectors/library-v4-downloads.json): the shared download queue
  (library-v4 §17) — the download rows' merge, poll answers, fallback, pruning and the release ranking. The cases
  are den-core's `policy-v1.json` ones for those ops, and den-core checks the two are equal.
- [`wire/profiles-v1.md`](wire/profiles-v1.md): the profile-aware household topology: one
  configuration-only household log, one ordinary library-v4 log per persistent profile, Owner/Kid/Visitor
  behavior, numeric maturity policy, owner-managed per-Kid title approvals, exact settings ownership, sticky local
  selection, backed-up/fenced initial migration and multi-profile reset. Its initial-migration contract includes
  the dormant den-edge storage surface for one durable exclusive attempt, verified pre-write backup, atomic
  in-place household rewrite, an atomic verified-backup recovery handoff, explicit fenced/idempotent backup restore
  and safe legacy stale-candidate retirement. Its multi-profile reset contract (§9.1) reuses that lock per library
  (household and every live profile) with atomic retire-and-release, an explicit successor commit, owner-only abort
  before it (deleting the unreferenced successor copies) and a journal-less Owner-PIN recovery that finishes
  retirement only with proof of the successor key and otherwise rolls back only while nothing is retired.
  It defines per-household `off`/`prepare`/`runtime` capability and wire-5 gating plus the migration state machines,
  without activating the split, deploying anything or changing an existing library's minimum.
- [`schemas/profiles-v1.schema.json`](schemas/profiles-v1.schema.json) and
  [`vectors/profiles-v1.json`](vectors/profiles-v1.json): the profile-directory, per-Kid approval and local-selection
  schemas, accepted/rejected directories and approval documents, numeric policy decisions, topology, ownership,
  selection, migration/recovery, storage transaction proofs, stale-library cleanup, reset and reset-lock cases. Validate them with
  `python3 tools/validate_profiles.py`.
- [`wire/preferences-v1.md`](wire/preferences-v1.md),
  [`schemas/preferences-v1.schema.json`](schemas/preferences-v1.schema.json), and
  [`vectors/preferences-v1.json`](vectors/preferences-v1.json): the atomic, profile-scoped subtitle preference
  and synced interface language shared by Apple and Web. Subtitle state preserves Automatic, Off, and a language,
  including the tombstone written by Web builds predating the explicit marker. Interface language distinguishes
  inheritable absence from explicit English and preserves unsupported future language codes. Validate with
  `python3 tools/validate_preferences.py`.
- [`wire/headings-v1.md`](wire/headings-v1.md),
  [`schemas/headings-v1.schema.json`](schemas/headings-v1.schema.json), and
  [`vectors/headings-v1.json`](vectors/headings-v1.json): semantic UI headings shared by Den clients. A heading
  carries a stable message id, bounded named arguments and an English fallback, while legacy strings remain
  readable during migration. Validate them with `python3 tools/validate_headings.py`.
- [`wire/source-presentation-v1.md`](wire/source-presentation-v1.md) and
  [`vectors/source-presentation-v1.json`](vectors/source-presentation-v1.json): provider-neutral source-list copy,
  readiness, availability tier, actions and structured media facts carried as additive Stremio output. Validate them with
  `python3 tools/validate_source_presentation.py`.
- [`wire/read-resources-v1.md`](wire/read-resources-v1.md) and
  [`vectors/read-resources-v1.json`](vectors/read-resources-v1.json): configured addon capabilities, catalogs,
  generic metadata/videos, sources, external actions and subtitles projected through stable namespaced identities
  into a provider-neutral client contract. Validate with `python3 tools/validate_read_resources.py`.
- [`wire/activity-events-v1.md`](wire/activity-events-v1.md) and
  [`vectors/activity-events-v1.json`](vectors/activity-events-v1.json): opt-in, profile-scoped play, progress and
  library activity delivery to addon event resources, including origin-only capture, bounded offline retry,
  possible duplicates and the forced-update boundary. Validate with `python3 tools/validate_activity_events.py`.
- [`wire/compatibility-v1.md`](wire/compatibility-v1.md),
  [`vectors/compatibility-v1.json`](vectors/compatibility-v1.json), and
  [`vectors/stremio-compat-v1.json`](vectors/stremio-compat-v1.json): the pinned Stremio fixture registry, standard
  consumer extension checks, source-form support matrix, and selectable neutral-contract subsets. Validate all or
  selected subsets with `python3 -B tools/validate_compatibility.py`.
- [`wire/hearth-jobs-v1.md`](wire/hearth-jobs-v1.md) and
  [`vectors/hearth-jobs-v1.json`](vectors/hearth-jobs-v1.json): durable provider-neutral preparation jobs owned by
  Hearth, including idempotent commands, one-time legacy queue conversion, the coordinated no-dual-scheduler
  cutover, client gates, Hearth-owned target resolution and display descriptors, restart recovery and shared-work cancellation. Validate them with
  `python3 tools/validate_hearth_jobs.py`.
- [`wire/follows-v1.md`](wire/follows-v1.md) and [`vectors/follows-v1.json`](vectors/follows-v1.json): a profile's
  follows (series, films, people) and its updates list: the two settings rows, the date-free event ids every device
  derives alike, the baseline set by a follow, and the episode/return/release windows. Validate with
  `python3 tools/validate_follows.py`.
- [`wire/recovery-code.md`](wire/recovery-code.md) (proposal): a recovery code that unwraps the library key on a
  new device, with no device that holds the library at hand. Argon2id-wrapped, stored at den-edge under a locator
  it cannot tie to a library.
- [`vectors/recovery-v1.json`](vectors/recovery-v1.json): codes, Argon2id and sealed entries for fixed inputs.
  Generated: `node tools/recovery-vectors.mjs > vectors/recovery-v1.json` (Node 24.7 or later).
- [`wire/assistant-v1.md`](wire/assistant-v1.md): an assistant's changes to a library with no Den open — requests
  den-mcp signs with a household's grant and seals (HPKE, X-Wing) to the library, den-edge queues unread, and devices
  check and apply through the tap path; the grant key's token claim and its wrap at rest. §15: reads — the watchlist,
  Continue Watching and Seen history devices publish sealed under each connection's read key.
- [`wire/playback-receipts-v1.md`](wire/playback-receipts-v1.md): encrypted, replay-safe terminal playback evidence
  from Hearth, queued opaque by den-edge and applied by a household client through the ordinary progress path.
- [`wire/playback-sessions-v1.md`](wire/playback-sessions-v1.md) and
  [`vectors/playback-sessions-v1.json`](vectors/playback-sessions-v1.json): the neutral source-selection,
  preparation, playback-session, renewal, replacement, track-control, receiver-intent, authorization, locale and
  coordinated minimum-version contract. It keeps source, job, preparation, session, continuity, receipt and URL identities
  separate; validate it with `python3 tools/validate_playback_sessions.py`.
- [`wire/playback-receipts-v2.md`](wire/playback-receipts-v2.md),
  [`schemas/playback-receipts-v2.schema.json`](schemas/playback-receipts-v2.schema.json), and
  [`vectors/playback-receipts-v2.json`](vectors/playback-receipts-v2.json): capability-gated profile-owned receipt
  routes for persistent Owner/Kid activity libraries, exact proof/route/envelope/queue/ACK semantics, Visitor and
  older-client fail-closed behavior, routed-only activation with v1 quarantine, replacement/deletion/rotation and
  deterministic authority/state fixtures. Validate them with `npm ci --prefix tools`,
  `node tools/playback-receipts-v2-size.mjs`, and `python3 tools/validate_playback_receipts.py`.
- [`wire/content-identity-v1.md`](wire/content-identity-v1.md) and
  [`vectors/content-identity-v1.json`](vectors/content-identity-v1.json): namespaced content and video identities for
  existing TMDB and addon-owned items, optional external mappings, addon lifecycle, deterministic legacy migration,
  maturity/tracker fallbacks and the wire-minimum-6 cutover. Validate with
  `python3 tools/validate_content_identity.py`.
- [`vectors/assistant-v1.json`](vectors/assistant-v1.json): keys, a sealed request, a token claim and a wrap for fixed
  inputs, and den-core's `assistant_*` cases with their answers. Generated by den-core: `DEN_SPEC_DIR=<this checkout>
  cargo test -p den-sync --test assistant write_assistant_vectors -- --ignored`.
- [`wire/routes-v1.md`](wire/routes-v1.md): den-edge's table of every address for each service, and the rule
  every client applies to it — order, health check, and the home check before a plain LAN address.
  [`wire/routes-v2.md`](wire/routes-v2.md) adds the `den` name (Hearth's combined install); the wire is unchanged.
- [`wire/capabilities-v1.md`](wire/capabilities-v1.md) and
  [`vectors/capabilities-v1.json`](vectors/capabilities-v1.json): the optional manifest field `denCapabilities`,
  which says what a Den addon offers so clients stop deciding it from the manifest id, with the id rule kept for a
  manifest without it. The vectors are written by hand; validate with `python3 tools/validate_capabilities.py`.
- [`wire/hearth-install-config-v1.md`](wire/hearth-install-config-v1.md) (`hearth-install-config/1`): how a Hearth
  addon URL carries its install's config — the sealed segment, the Den addon's config JSON, `/config-key`, the
  install id and epoch, revocation and its refusals, play tickets and their lifetime, and what a leaked config URL
  or ticket grants.
- [`wire/atlas-api-v1.md`](wire/atlas-api-v1.md) (`atlas-api/1`): den-atlas's HTTP API — the Stremio routes, the
  dataset descriptor, `/index/*`, the billboard, airing, `/embed` and health — with its status codes, error codes,
  `X-Den-Degraded` values and prose guard. [`vectors/atlas-api-v1.json`](vectors/atlas-api-v1.json) is the
  machine-readable route table, [`schemas/atlas-api-v1.schema.json`](schemas/atlas-api-v1.schema.json) the response
  envelopes, and [`vectors/atlas-filter-canonical-v1.json`](vectors/atlas-filter-canonical-v1.json) the
  `/index/filter` canonical URL cases (written by hand in den-atlas, copied here). Validate with
  `python3 tools/validate_atlas_api.py`; add `--schema <file>` to compare the table with a `/index/schema.json`
  captured from a running atlas.
- [`wire/edge-api-v1.md`](wire/edge-api-v1.md) (`edge-api/1`): den-edge's client routes no other file covers —
  `/config`, `/capabilities/profiles`, guests and grants with the `/<addon>/~<gid>` relay facade, the TMDB, ratings,
  warnings, SkipDB and title-metadata proxies, and the diagnostics beacons — with their credentials, status codes,
  error codes, cache headers and limits. [`vectors/edge-api-v1.json`](vectors/edge-api-v1.json) is the
  machine-readable route table. Validate with `python3 tools/validate_edge_api.py`.
- [`wire/store-v5.md`](wire/store-v5.md): the current single mmap'd artifact den-atlas serves from — every
  per-title signal and both vector matrices in one columnar file. Written by den-dataset, read by
  den-core's `den-store`. v5 adds sparse public-authority rating evidence for title details;
  [`wire/store-v4.md`](wire/store-v4.md) added conservative numeric maturity ages; [`wire/store-v3.md`](wire/store-v3.md)
  added structural-affinity profiles and [`wire/store-v2.md`](wire/store-v2.md)
  made `franchise` a list and [`wire/store-v1.md`](wire/store-v1.md) is the layout before that.
- [`vectors/store-v5.json`](vectors/store-v5.json) and `vectors/store-v5.store`: a three-title store and
  the values a correct reader gets out of it, covering a facts-only row, a declined facet, a genre Q-id
  that maps to two TMDB ids, a title in two raw series, a curated franchise spanning film and TV,
  premise tags shared across two titles, other versions of both kinds, Jev More Like This scores
  that are not symmetric, and fan picks for a title asked with picks, one asked with none and one never
  asked.
  Generated: `python3 tools/store-fixture.py
  --build-store ../den-dataset/pipeline/build_store.py` — by the real writer, so it cannot agree with a
  reimplementation instead of with the format.
- [`vectors/store-v1.json`](vectors/store-v1.json) and `vectors/store-v1.store`: the same titles as the
  last store-v1 writer wrote them. Frozen, not regenerated: a reader that still accepts v1 tests against it.
- [`tools/README.md`](tools/README.md): reusable operational HTTP checks for the seven Den services, with
  explicit profiles for their credentials and routing differences.

A change to a format is a new version file, never an edit to a released one.

## License

MIT
