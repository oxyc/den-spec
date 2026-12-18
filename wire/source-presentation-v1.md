# Source presentation v1

This contract lets Den show Hearth's source-list wording without teaching clients about providers, accounts,
torrents or seeders. It covers listing only: selecting a source, creating or controlling playback sessions, and
creating or cancelling preparation jobs belong to later contracts.

## Request and advertisement

A Den-aware Stremio stream request adds `denInterfaceLocale=<BCP-47 tag>` and
`denSourcePresentationClient=<non-negative safe integer>` to the stream URL. Every operation that produces this
contract's display text MUST receive both values; `Accept-Language` and a stored profile default are not substitutes.
A cache key includes the exact requested locale, even when the producer falls back to another language.

The ordinary Stremio response remains `{ "streams": [...] }` and adds:

```json
"denSourcePresentation": {
  "version": 1,
  "minimumClientVersion": 1,
  "interfaceLocale": "sv-SE"
}
```

`interfaceLocale` echoes the requested locale. The two version numbers are safe integers in this Den contract,
not app-store version strings. A Den client below `minimumClientVersion`, or one that does not support `version`,
MUST show Update Required and MUST NOT interpret the sources. A known Den client below the minimum receives HTTP
426 with `{"error":"client_update_required","version":1,"minimumClientVersion":1}`. This deployment is a
coordinated cutover; producers need not maintain two Den extension shapes indefinitely.

## Stream extension

`name` and `description` are optional, independent Stremio display strings. A client renders each present value
verbatim and never parses, ranks, selects, retries or changes controls from either one. When either is present,
missing display fields stay absent. Only when both are absent does a client render the legacy `title` as one
verbatim block; it never splits or classifies `title`.

Each extended stream adds `denSource`:

```json
{
  "name": "4K HDR",
  "description": "TorBox · Ready",
  "denSource": {
    "sourceOptionId": "src_H7sm9wQ2",
    "readiness": "ready",
    "availability": "instant",
    "actions": ["play"],
    "media": {
      "container": "mkv",
      "videoCodec": "hevc",
      "audioCodecs": ["eac3"],
      "frameRate": {"numerator": 24000, "denominator": 1001},
      "languages": ["en", "sv"],
      "sizeBytes": 12884901888
    }
  }
}
```

`sourceOptionId` is an opaque, non-empty identifier scoped to the source authority. It stays stable across list
refreshes while the same option exists and MUST NOT be derived from an expiring media URL. It expires when that
option does. It is never a content/video id, `behaviorHints.bingeGroup` continuity id, playback-session id,
preparation-job id, or media URL; those concepts keep their separately named fields and lifetimes. `denSource`
contains exactly required `sourceOptionId` and `actions`, plus optional `readiness`, `availability` and `media`.

Readiness is neutral:

| `readiness` | Meaning | Actions v1 may advertise |
| --- | --- | --- |
| `ready` | Deliverable now | `play` |
| `preparing` | Existing work may make it deliverable | none |
| `unavailable` | Not deliverable now | `prepare` |
| `unknown` or absent | Producer did not report readiness | none |

`actions` is an array, contains no duplicates, and grants only the listed user-initiated action. Listing and
refreshing are read-only: they do not play, prepare, create a session or job, or switch an account. In particular,
unknown readiness never becomes ready and never starts preparation.

`availability` is an optional, neutral tier saying how readily the option can be played. It lets a client show
that one option is likelier or quicker to prepare than another without the producer exposing how it knows:

| `availability` | Meaning |
| --- | --- |
| `instant` | Ready to play now: prepared or cached, or a link played as it is |
| `strong` | Needs preparing; preparation is very likely to succeed and to be quick |
| `fair` | Needs preparing; preparation is likely to succeed |
| `weak` | Needs preparing; preparation may be slow or may not finish |
| `unavailable` | Cannot be prepared now |

When `availability` is present it agrees with readiness and actions:

- `readiness: ready` has `availability: instant`, and `instant` appears only with `readiness: ready`.
- `readiness: unavailable` without a `prepare` action has `availability: unavailable`.
- `readiness: preparing`, or a `prepare` action, has `strong`, `fair` or `weak`, or `unavailable` when the
  producer knows nothing can fetch the option.

Absent `availability` means the producer did not report a tier; the client shows none and never infers one from
readiness, display text or `media`. A client MUST treat a value it does not recognise exactly as absent, so later
versions may add tiers without a version bump. Like readiness, the tier only describes the option: it grants no
action, and a client never plays or prepares an option because of it.

`media` keeps playback facts machine-readable. Its optional members are `container`, `videoCodec`, `audioCodecs`,
rational `frameRate`, BCP-47 `languages`, and non-negative safe-integer `sizeBytes`; display text cannot override
them. Standard Stremio `subtitles` and `behaviorHints.bingeGroup` remain structured alongside the extension and
are retained unchanged. Expiring `url`, `ytId`, `infoHash` and `fileIdx` also retain their standard meanings.

## Compatibility and support boundary

These fields are additive Stremio output and work with stock Stremio consumers today: consumers that do not know
them ignore them and continue using standard stream fields. A response without `denSourcePresentation` is legacy
Stremio output; Den uses the standard fields and the `title` fallback above. If the response advertises this
contract but a stream omits `denSource`, Den treats that stream as unknown with no Den action, not as ready.

This does not claim broad inbound Stremio compatibility. Arbitrary manifests, resource kinds, identities,
configuration and catalog extras remain planned in den-spec #121; unsupported features stay planned or
unsupported until that contract and its end-to-end fixtures say otherwise.
