# Read resources, v1

The provider-neutral contract by which Hearth exposes configured addon discovery and playback choices to Den.
The first adapter consumes Stremio manifests and `catalog`, `meta`, `stream`, and `subtitles` resources, but none
of those transport details becomes client policy. Activity resources are outside this contract.

[`../vectors/read-resources-v1.json`](../vectors/read-resources-v1.json) is normative for projection and support.

## 1. Cutover and projection context

Every request advertises `x-den-read-resources: 1`, product and positive safe-integer build in `x-den-client` and
`x-den-client-version`, and the selected profile and BCP-47 interface locale. `GET /read/capabilities` returns
`{"v":1,"readResources":1,"minimumClientVersion":<build>,"minimumLibraryWire":6}` for that product.
An older build, unsupported contract, or library below wire 6 receives HTTP 426 with the same versions plus
`{"error":"update_required"}`. Once activated there is no legacy projection or dual write.

The trusted gateway resolves the selected profile to an exact projection context:

```json
{"interfaceLocale":"en-US","profileId":"owner","contentPolicy":{"maximumAge":null,"unknownRatings":"allow","revision":"policy-7"}}
```

Hearth validates this context against the authenticated profile. It applies profiles-v1 maturity and approval
rules before returning catalog, metadata, video, stream, subtitle, or direct-open results. Every projection and
cache key includes the exact locale, profile id, policy values, policy revision, and applicable Kid approval.
Display text is localized for `interfaceLocale`; clients never parse it into policy.

## 2. Addon and capabilities

Each installation has the stable `addon:<authority>` assigned by content-identity-v1. The upstream manifest id,
version, name, description, endpoint, configuration and credentials are attributes: changing them does not re-key
content. Two installations of the same manifest remain different authorities.

An addon projection contains its authority, upstream manifest id/version and display fields, configuration state
and field schema, `resources`, and `catalogs`. Configuration fields retain their original key, kind, label,
required flag, default and choices; saved password values are never returned. A catalog retains its original
`id`, `type`, name, and ordered `extras`. Each extra has its exact name, `required`, optional choices and optional
`maximumSelections`. This includes `search`, `genre`, `skip`, `country`, `date`, and addon-defined names. Request
`arguments` are string or string-array values keyed by those names. Required values are enforced; unknown but
declared values are forwarded, not discarded. `skip` is an opaque decimal offset to clients, not a page token.

Every declared resource is visible with its original name, types and id prefixes and one support state:

| State | Meaning |
|---|---|
| `declared` | The addon declared it; Den cannot safely interpret or invoke it. |
| `recognized` | Den understands the declaration but this deployment cannot invoke and project it. |
| `executable` | Hearth can invoke and project it, but no named end-to-end fixture is passing. |
| `tested` | A named fixture covers the full adapter-to-client projection and this deployment passes it end to end. |

Only `executable` and `tested` resources may be invoked. State is never upgraded merely because a manifest
declares a familiar name. Unsupported custom resources therefore remain visible instead of being silently
claimed. The compatibility matrix names its fixture evidence; missing evidence cannot produce `tested`.
The vectors state the required target matrix; an implementation advertises `tested` only after replaying that
evidence through its real adapter, Hearth route and client.

## 3. Identities and requests

Catalog and metadata item identity is exactly content-identity-v1:

```json
{"namespace":"addon:11111111111111111111111111111111","type":"series","id":"shared"}
```

`type` and `id` are the addon's original strings. Each episode or other video carries a video identity whose
content is that exact identity and whose `id` is the original video id. A missing TMDB, IMDb or tracker mapping
means an empty `external` array; it never drops or re-keys the item. Equal local type/id values from two addon
authorities never collide.

Neutral operations are `catalog`, `metadata`, `sources`, and `subtitles`. A catalog request names authority,
catalog id/type and `arguments`. Other requests carry the stable content/video identity plus the mutable addon
locator from content-identity-v1. Hearth alone turns the locator into today's configured upstream request.

## 4. Metadata projection

Catalog rows and metadata preserve original ordering and expose `identity`, `name`, `external`, `minimumAge`, and
optional `artwork`, `facts`, `links`, `trailers`, `videos`, and `behavior`. `artwork` covers poster, background,
logo, banner and shape. `facts` covers description, release information/time, runtime, genres, language, country,
rating, directors, cast, writers and awards. Links become neutral `action` objects; website and arbitrary web
links use `{"kind":"external","url":...}`. Internal addon links are resolved to a Den catalog/content action or
remain unsupported, never executed as an arbitrary URL.

Videos preserve original id, title, release time, season/episode coordinates, artwork, overview, availability,
schedule bounds, runtime, genres, people, ratings and links. `behavior` preserves default-video, live and
scheduled-video hints without deriving identity from them. Inline video streams are projected by §5 exactly like
a stream-resource answer. Unknown upstream fields may be retained server-side but are not assigned client meaning.

## 5. Sources, external actions, and subtitles

A stream answer becomes ordered `sources` plus ordered `externalActions`. A source uses source-presentation-v1's
opaque `sourceOptionId`, independent display `name`/`description`, readiness, allowed actions, structured media,
subtitles, country restrictions and opaque binge continuity. Upstream URL, YouTube, torrent, archive, proxy and
header details stay behind Hearth and are consumed through playback-sessions-v1. They are not client identities.
For an ordinary stock stream without `denSource`, Hearth assigns the opaque option id; an invocable media locator
projects as ready/play, while supported size, country, subtitle and binge hints keep their neutral structured form.

An upstream external URL is never a source or playable media. It becomes
`{"kind":"external","label":<display text>,"url":<https URL>}` in `externalActions`, requiring an explicit open.

Subtitle output is ordered `tracks` with addon-local `id`, `language`, optional display `label`, and expiring
`delivery.url`. The id is scoped to that addon response and is not content/video identity. The request retains
video hash, byte size and filename hints as neutral optional locator inputs; URLs may renew without changing
content or video identity.

## 6. Compatibility boundary

The v1 adapter covers stock Stremio manifest resources, per-resource type/id-prefix filters, configuration,
catalog extras, generic metadata/videos, ordinary streams, stream subtitles and subtitle resources. It is a
practical superset: addon-owned types and ids and declared extras are preserved rather than restricted to Stremio
UI conventions. Activity resources, addon catalogs, player/library callbacks and an unknown custom resource stay
visible at their stated support level until their own contract and end-to-end evidence exist.
