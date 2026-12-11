# Compatibility fixtures, v1

This corpus is the shared executable boundary for Den's Stremio adapter and provider-neutral contracts. Feature repositories run the subsets they implement; loading a JSON object successfully is never itself a support claim.

[`../vectors/compatibility-v1.json`](../vectors/compatibility-v1.json) is the registry and only compatibility matrix. Its schema is [`../schemas/compatibility-v1.schema.json`](../schemas/compatibility-v1.schema.json). The transport fixture is [`../vectors/stremio-compat-v1.json`](../vectors/stremio-compat-v1.json).

## Upstream pin

V1 pins the Stremio Addon Protocol to `Stremio/stremio-addon-sdk` commit `796ca01c87496df18315e73aab30fa7d87227296`. The registry names every pinned protocol document used by the
fixtures. A later upstream revision requires a new corpus version or an explicit review proving that its changes
do not affect this corpus.

## Evidence levels

The matrix levels are cumulative:

| Status | Claim |
| --- | --- |
| `declared` | A manifest or fixture contains the feature; no decoder claim follows. |
| `recognized` | The pinned shape is decoded into a known neutral kind, but it is not invoked. |
| `executable` | A named runner fixture invokes the mapping or contract and matches its expected output. |
| `tested` | Named end-to-end evidence crosses the boundary stated by the feature row. |

Every fixture has its own stable version, subset tags, evidence class and exact expected runner output. A `tested`
row must name at least one fixture whose evidence class is `end-to-end`; parsing or a schema match cannot satisfy
that rule. The Stremio fixture's end-to-end boundary is deliberately narrow: fixture addon response through the
pinned standard-consumer projection. It proves that standard consumers ignore Den extensions, not that a Den
feature repository has shipped an adapter or playback path.

The source-form rows keep declaration, recognition, invocation and the standard-consumer end-to-end check
separate. In particular, an unknown future locator is only declared, `externalUrl` is recognized as an action but
not opened by this harness, `ytId` and `infoHash` are recognized without an execution claim, and the NZB and
archive locators cite the Den read-resource mapping that projects them as ready/play. The URL carrying a
`denSource` extension is tested only for standard-consumer compatibility.

## Fixture coverage

The transport addon covers manifest resources; catalog search, genre, skip, required country and addon-defined
extras; addon-owned catalog and metadata ids; episodic videos; streams; subtitles; two authorities reusing one
local id; and enabled player/library events. Its expected standard projections omit `denReadResources`,
`denIdentity`, `denVideo`, `denSourcePresentation`, `denSource` and `denTrack` while retaining the pinned standard
fields.

`denManifests` holds the manifests of Den's own addons as a stock client receives them: den-atlas's (region `auto`,
labels loaded, title search on) and an installed Hearth `/den` install's (all three members, an install id). Their
shapes follow the real manifest builders; every value is synthetic. Each case's `standardExpected` is the pinned
standard projection: top-level fields of the pinned manifest format, resource objects as `{name, types, idPrefixes}`,
catalogs as `{type, id, name, extra}` and extras as `{name, isRequired, options, optionsLimit}`. The runner checks
that the projection matches, that it keeps every field the pinned format requires, and that it drops only top-level
fields named `den…` (`denAttribution`, `denCapabilities`, `denInstallId`). Catalog-level Den fields (atlas's
`heading`, `denProviderId`, `denProviderIds`) fall away in the catalog projection.

The registry reuses the released source-presentation, content-identity, playback-session, Hearth-job,
read-resource and activity-event fixtures. This keeps one authoritative expected result for each neutral contract
and lets feature repositories select only their boundary.

## Runner

Run all lightweight compatibility fixtures:

```sh
python3 -B tools/validate_compatibility.py
```

List or select subsets (repeat `--subset` to combine them):
```sh
python3 -B tools/validate_compatibility.py --list-subsets
python3 -B tools/validate_compatibility.py --subset read-resources --json
python3 -B tools/validate_compatibility.py --subset playback --subset jobs
```

The runner has no network or third-party-package dependency. Feature repositories should invoke the subset named by their producer/client issue and additionally replay the same fixture through their real adapter or client
before recording end-to-end support.
