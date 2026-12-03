# Namespaced content and video identity, v1

The stable identity shared by library state, playback and addon requests. This is a contract-first cutover;
implementation and client adoption are separate work. `MUST` rules prevent two titles or videos from sharing state.

## 1. Identity

A content identity is exactly:

```json
{"namespace":"tmdb","type":"movie","id":"550"}
```

All three values are non-empty UTF-8 strings. `namespace` and `type` are at most 64 bytes and `id` at most 512
bytes. Decoders do not trim, case-fold, Unicode-normalize or parse addon values. An identity is the three strings
together; an external mapping, title, URL or addon configuration never changes it.

- Existing Den content uses namespace `tmdb`, type `movie` or `tv`, and the positive TMDB integer written as
  canonical decimal. Thus legacy `{"type":"movie","id":550}` becomes the example above, one-to-one.
- Addon-owned content uses `addon:<authority>`, where `authority` is the 32 lowercase-hex identifier on Den's addon
  installation record. `type` and `id` are the addon's original request type and item id verbatim. A TMDB-looking
  addon id is not a TMDB identity.
- Registered external authorities use their stable lowercase name (`imdb`, `trakt`, `tvdb`, and so on). They are
  mappings unless that authority originally owns the item; no implementation invents an id in another namespace.

A video identity is exactly `{"content":<content identity>,"id":<video id>}`. The addon video id is preserved
verbatim. A non-episodic addon item without a separate video id uses its content id. Existing TMDB films use
`movie`; existing episodes use `episode:<season>:<episode>`, with canonical non-negative decimal coordinates.
Those two tokens are Den's deterministic legacy coordinates, not claimed TMDB video entity ids.

A video group identity is exactly `{"content":<content identity>,"id":<group id>}`. It names a reset scope such as
an addon's season or channel group without parsing the video's opaque id. Existing TMDB seasons use
`season:<season>` with the same canonical coordinate. A grouped video document carries its group identity; its
content MUST equal the video's content.

The storage key is `c1:`, `v1:` or `g1:` followed by unpadded base64url of UTF-8 RFC 8785 JCS of the applicable object.
Keys are never made by joining fields with punctuation. Identity objects reject missing or unknown members.

## 2. Addon authority lifecycle

Den creates an authority once with the addon installation record and syncs and backs it up with that record. The
manifest id, display name, configuration, credentials, URL and URL renewal are attributes, not identity. Editing
any of them keeps the authority. Disabling or uninstalling keeps the dormant record while any library, saved item,
progress or receipt names it; reconnecting that record on reinstall restores the same identities.

"Install as new" always creates a new authority. A second installation also gets a new authority even when its
manifest id, origin, type and local item ids equal another installation's. A manifest cannot choose or reclaim an
authority. If reinstall cannot unambiguously select a dormant record, Den offers the records to the owner instead
of guessing; choosing none creates a new authority. Removing configuration may make sources unavailable, but it
does not re-key or delete saved state.

## 3. Mappings and facts

Metadata may carry `external`, a set of content identities from non-addon authorities. It is optional. Each member
is independently validated and the set is ordered by its JCS bytes for transport. Adding or removing a mapping
does not merge, split or re-key the primary content/video identity. Two primaries that map to the same TMDB or IMDb
item remain two primaries unless a later, explicit user-facing merge contract says otherwise.

`minimumAge` remains `0..18` or unknown as in profiles-v1. Missing addon maturity metadata and a failed external
lookup both mean unknown, never zero. The active profile's ordinary `unknownRatings` and explicit Kid approval
rules apply before discovery display, direct opening, playback and source requests.

A tracker adapter declares the namespaces, types and video forms it represents. It uses the primary identity when
supported; otherwise it may use exactly one supported external mapping. With none, an unsupported content type
(including live content), or ambiguous supported mappings, delivery settles as `skipped:unsupported_identity`.
Progress and receipts stay saved in Den. An addon id is never sent in a TMDB/IMDb field and an unrepresentable
delivery is not retried forever.

## 4. Format-6 records

Format 6 uses library-v4's framing, bounds, stamps, CAS/write-back and unknown preservation. It replaces v4's
numeric title/season layout with title, video-group and video logical documents. Their logical names (and HMAC
inputs) are exactly `title:<c1 key>`, `group:<g1 key>` and `video:<v1 key>`. The identity carried by a document MUST
reproduce the key in its name.

```json
{"format":6,"kind":"title","content":{"namespace":"addon:11111111111111111111111111111111","type":"movie","id":"local-7"},"status":{"value":"watchlist","at":[1790000000000,0,"a1b2c3d4e5f60718"]}}
{"format":6,"kind":"video","video":{"content":{"namespace":"addon:11111111111111111111111111111111","type":"movie","id":"local-7"},"id":"local-7"},"register":{"progress":{"value":0.4,"at":[1790000001000,0,"a1b2c3d4e5f60718"],"viewing":1,"seconds":420},"imported":false,"plays":{},"cleared":null}}
```

A title document has `format`, `kind`, `content`, and any of library-v4's title fields except `resume` and `watch`;
those are video state. It also has optional `videosReset`, the covering content reset. A video-group document is
exactly `format`, `kind: "video-group"`, `group`, `videosReset` plus preserved unknowns. A video document has
`format`, `kind`, `video`, `register`, optional `group`, and preserved unknowns. `register` is exactly a library-v4
episode register: `progress`, `imported`, `plays`, and `cleared` have the same shapes and merge rules.

`videosReset` merges by later stamp, null lowest, in both the title and group document. Deriving a video always
reads the title's content reset and, when `group` is present, that exact group's reset; the later one covers the
register exactly as library-v4 applies `episodesReset` and `seasonReset`. A content reset writes only the title
document, and a group reset writes only the group document. It MUST NOT be expanded into the video documents known
to the resetting device: a video row held offline or first discovered after the reset would otherwise carry no
reset and could resurrect progress or a play. Merge keeps the covering documents independently, so such stale
per-video state remains hidden in every arrival order. A fresh write issues past every covering reset it read.
This preserves library-v4's series/season reset guarantee for opaque addon videos.

Document unknowns use library-v4 §6, with `videosReset` as a monotone newest stamp for title/group documents.
Merges remain commutative, associative and idempotent. Progress/resume is `register.progress`; watched state comes
from `plays`/`cleared`; a live or non-episodic video uses the same shape without an invented group.

Format-6 delivery documents keep library-v4 §9 fields and merge, replace `title` with `content`, and replace an
episode target with `video`; their names are exactly `dlv:<provider>:<account>:<c1 key>` for title targets and
`dlv:<provider>:<account>:<v1 key>` for video targets. A per-video document contains the exact `content` and
`video`, and its single target entry is keyed `watch`; the value retains library-v4's
`[class, viewing, watchedAt, valueStamp, settleOrder, sending?]` shape. It never keys the entry by a parsed episode
coordinate. No format-4 document accepts these fields, and a format-6 writer never writes a numeric title/season
document.

Playback-receipts-v2's routed envelope, AAD, HPKE domain, queue and replay rules stay v2. In an activated identity-v1
household its §7 plaintext instead contains `identityVersion:1` and `video:<video identity>`, omits
`title`/`season`/`episode`, and is allowed up to 1,792 JCS bytes; playback-receipts-v2's 2,928-decoded-byte /
3,904-base64url-character sealed transport bound includes that full maximum. All other receipt members and checks
are unchanged.
The nested content is the receipt's content identity. Applying it writes that exact video document and the replay
row atomically under playback-receipts-v2 §8. A completed receipt writes progress 1 **and** the visible play for
receipt viewing 0; progress alone is not completion. A legacy plaintext is accepted only before activation.

The content identity keys saved/title state. The video identity keys resume, video selection, watched state,
playback receipts and subtitle preference/selection.

Source and subtitle requests carry both stable identities plus a mutable locator:
`{"addon":"addon:<authority>","type":<original type>,"id":<original request id>}`. The authority resolves through
the current installation record to today's configuration and URL. Locators, stream URLs, subtitle URLs and track
ids are not identity and may be renewed without changing saved state. For addon-owned content the locator values
normally equal its original fields; a source addon serving TMDB content may instead use its own IMDb-based locator.

## 5. Kid approvals

On activation profiles-v1 §5.1 approval documents become `format:6, schema:2`. Their logical name, ownership and
merge do not change, but every approval key is exactly the title's `c1:` key. This permits addon-owned titles and
keeps two addons' equal local ids separate. The migrator maps schema-1 `movie:<id>`/`tv:<id>` keys to the canonical
TMDB content key, copies each stamped entry and every extension byte-for-byte, and then writes schema 2. The mapping
is one-to-one; if replay meets an already-created destination, the ordinary per-key approval merge decides it.
Tombstones are migrated too. Until the household activates, schema 1 remains authoritative; afterwards schema 1 is
neither read nor written, so existing approvals are preserved without dual writes.

## 6. One-time migration and cutover

Content identity v1 is the explicit **library wire minimum 6** cutover. Participants are the household control
library and every live persistent-profile activity library named by its profiles directory (or the single activity
library in a household without profiles); Visitor and deleted/dormant profile libraries do not participate.

Den-edge durably records one `identity-cutover-v1` record under the household id: `{attempt,state,libraries}`, where
`attempt` is 32 lowercase hex, `state` is `preparing` or `active`, and `libraries` is the fixed sorted participant
set. The `active` record is the household activation marker. While `preparing`, mutations to every participant return the
existing `409 migration_in_progress`; reads continue. Each generation-changing library rewrite converts title,
video and delivery documents by §4, approvals by §5, and atomically raises that library's minimum to 6. Film
`resume`/`watch` becomes its `movie` video register; each episode register becomes its derived episode video;
all stamps, extensions, values, plays, progress, receipts and saved timestamps are copied exactly. A legacy series
`episodesReset` becomes the title document's
covering `videosReset`; each `seasonReset` becomes its `group:<g1 key>` document's `videosReset`. Neither reset is
copied into a finite set of video rows. Settings and addon authorities are not recreated.

After every listed library is at minimum 6 and verifies its format-6 rows, one durable commit changes the marker to
`active` and releases the mutation fence. A crash before any rewrite may abort; after the first rewrite recovery
must replay the same attempt and roll forward. Rewrites and the final transition are idempotent, so partial failure
cannot expose mixed writes or require rollback. During recovery clients show setup in progress; they never treat an
empty projection as the library. There are no dual writes, and an active marker/minimum never falls back.

At minimum 6 only the v1 shapes are read or written. Requests with `x-den-wire < 6` use the generic library gate:
HTTP 426 `{"error":"upgrade_required","min":6}`. A capable client maps minimum 6 to the blocking content-identity
update flow. Queued legacy TMDB operations are translated by the same deterministic rules after update. The fixtures in
[`vectors/content-identity-v1.json`](../vectors/content-identity-v1.json) pin identities, migration and policy.
