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

The storage key is `c1:` (or `v1:`) followed by unpadded base64url of UTF-8 RFC 8785 JCS of the applicable object.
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

## 4. Where identity is used

The content identity keys library/title entries, watchlist and other saved items. The video identity keys resume,
episode/video selection, watched state, playback receipts and subtitle preference/selection. Every receipt carries
both identities; a receiver rejects a video whose nested content differs from the receipt content.

Source and subtitle requests carry both stable identities plus a mutable locator:
`{"addon":"addon:<authority>","type":<original type>,"id":<original request id>}`. The authority resolves through
the current installation record to today's configuration and URL. Locators, stream URLs, subtitle URLs and track
ids are not identity and may be renewed without changing saved state. For addon-owned content the locator values
normally equal its original fields; a source addon serving TMDB content may instead use its own IMDb-based locator.

## 5. One-time migration and cutover

Content identity v1 is the explicit **library wire minimum 6** cutover. Before activation, all current household
clients that can write library/playback state must advertise wire 6 and content identity 1. The migrator rewrites
every legacy TMDB content coordinate and derived film/episode video coordinate by the rules in §1, rewrites row
names from their new keys, preserves all stamps, values, plays, progress, receipts and saved timestamps exactly,
and raises the library minimum to 6 in the same generation-changing commit. Profile households do this for every
live activity library before marking the household activated. Settings and addon authorities are not re-created.
New title, season and delivery documents carry `format: 6`, replace their old `title` with the content identity,
and otherwise retain library-v4's fields and semantics; their names use the `c1:` key rather than colon-joining the
identity. A new progress/receipt record uses the `v1:` key. The new name is checked against the identity it carries.

At minimum 6 only the v1 shapes are read or written. Requests below wire 6 receive HTTP 426
`{"error":"content_identity_v1_required","minimum":6}` and clients show the blocking force-update flow; they do
not open a blank library. Queued legacy TMDB operations are translated by the same deterministic rule after update.
There was no legacy addon-owned shape to translate. There is no dual write, fallback to numeric title fields, or
rollback to a lower minimum. The fixtures in
[`vectors/content-identity-v1.json`](../vectors/content-identity-v1.json) pin identities, migration and policy.
