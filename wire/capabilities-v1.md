# Capabilities v1

What a Den addon can do, said by the addon. A Den client used to decide that from the manifest's `id`
(`com.den.atlas`, `com.den.hearth`); with this field it reads what the manifest declares instead, and keeps the id
rule only for a manifest that declares nothing.

## 1. The manifest field

A Den addon's manifest (a Stremio manifest; stock clients ignore unknown fields, as with `denInstallId` and
`denAttribution`) may carry:

```json
{
  "id": "com.den.hearth",
  "denCapabilities": ["playbackSessions", "readResources", "jobs", "activity", "trailers", "wakeController", "segmentScan"]
}
```

- **A list of names.** Order carries no meaning and a repeated name counts once.
- **Unknown names are ignored,** so an addon may declare a capability a client doesn't know yet.
- **A field that isn't a list of strings counts as absent** — a string, an object, `null`, or a list with any element
  that isn't a string. The client then applies §3, as it would to a manifest without the field.
- **Optional.** A manifest without it is judged as before this spec (§3).

## 2. The names

| Name | What the addon offers | Pre-capability rule (§3) |
|---|---|---|
| `dataset` | Den's dataset protocol: `GET <base>/dataset`, catalogs that honour the client's content-policy query, catalog metas a client may share through its title metadata cache, and title maturity lookups. | id `com.den.atlas` |
| `playbackSessions` | The install may be a household's playback authority, with the neutral playback operation under `<base>/playback` (playback-sessions-v1). | id `com.den.hearth` |
| `readResources` | The configured-addon read projection under `<base>/read` (read-resources-v1). | id `com.den.hearth` |
| `jobs` | Durable preparation jobs under `<base>/jobs` (hearth-jobs-v1). | id `com.den.hearth` |
| `activity` | Addon activity delivery under `<base>/activity` (activity-events-v1). | id `com.den.hearth` |
| `trailers` | Trailer metas at the install origin's `/reel` mount, rather than at the manifest's own base. | id `com.den.hearth` |
| `wakeController` | `PUT <base>/wake/target` registers a TV for wake (wake-controller-v1). | id `com.den.hearth` |
| `segmentScan` | den-remux's segment scanner accepts this install as the source of an episode's releases. | id `com.den.hearth` |

`<base>` is the install URL without `/manifest.json`.

## 3. The rule

For each name a client branches on, it asks one question — does this manifest support it?

1. **The field is present and valid** (§1): the answer is whether the list contains the name. Nothing else decides
   it: not the id, and not the absence of other names.
2. **Otherwise:** the answer is the pre-capability rule in §2 — the manifest's `id` equals the id named there.

A trailer source follows the same rule. A manifest that serves `meta` and whose field is present is asked for
trailers only when it supports `trailers`, and then at its origin's `/reel`. A manifest without the field keeps the
pre-capability behaviour: Hearth's at `/reel`, Atlas never, any other addon at its own base.

## 4. What a capability does not change

A capability replaces only the id comparison. Every other check a client makes stands, in the same order:

- the resource the manifest declares (`stream`, `meta`, `catalog`, `dataset`);
- install validation — Hearth's combined install shape, minted install id and managed route (routes-v1 §4);
- a dataset's signature against the key the user pinned;
- the live, versioned probes (`<base>/playback/capabilities`, `<base>/activity/capabilities`) and their answers;
- where a browser may ask an addon at all (routes-v1, attribution-v1).

A declared capability is a claim made by the addon, worth exactly what its `id` was worth before: anyone can write
either into a manifest. It never makes an addon a household authority or exempts it from a content policy on its
own; the checks above do that.

## 5. Emitters

A first-party addon declares the same names on every manifest it serves, configured or not and whatever members an
install has, so a client following §3.1 reaches the same answer it reached by id:

| Addon | `denCapabilities` |
|---|---|
| den-atlas (`com.den.atlas`) | `["dataset"]` |
| den-hearth (`com.den.hearth`) | `["playbackSessions", "readResources", "jobs", "activity", "trailers", "wakeController", "segmentScan"]` |

Whether a member is configured is still said by `resources`; a capability whose resource is missing is never used.

## 6. Compatibility

- A stock Stremio client ignores the field.
- A client from before this spec ignores the field and keeps deciding by id. Because §5's lists match what the ids
  implied, it behaves exactly as before against a new addon.
- A client following this spec against an addon from before it finds no field and decides by id (§3.2), exactly as
  before.

`vectors/capabilities-v1.json` holds manifests and the answer for every name; `tools/validate_capabilities.py` is the
reference rule.
