# Atlas API v1

The HTTP contract of den-atlas, the dataset addon: the Stremio routes a stock client uses, the Den `dataset`
resource, the `/index/*` query routes, the billboard, the airing schedule, the query-embed proxy and the
operational routes. **Contract version: `atlas-api/1`.**

This file describes what atlas serves; it does not change it. The machine-readable route table is
[`vectors/atlas-api-v1.json`](../vectors/atlas-api-v1.json), the response envelopes are
[`schemas/atlas-api-v1.schema.json`](../schemas/atlas-api-v1.schema.json), and the `/index/filter` canonical URL
cases are [`vectors/atlas-filter-canonical-v1.json`](../vectors/atlas-filter-canonical-v1.json). Validate all three
with `python3 tools/validate_atlas_api.py`.

The field-level detail of each `/index/*` answer is published by atlas itself at `GET /index/schema.json`
(§5.2). This contract fixes what a client may rely on across atlas releases: the routes, their parameters, the
status codes, the error bodies, the headers and the degraded reasons. Where `/index/schema.json` and this file
disagree on a route's presence or parameters, that is a contract break to fix in one of them; the route table marks
the one route atlas serves without listing it there (`/index/kids-home.json`) with `inIndexSchema: false`.
`python3 tools/validate_atlas_api.py --schema <captured /index/schema.json>` lists the routes either side lacks.

## 1. Conventions

- **Methods.** Every read route answers `GET` and `HEAD`. `POST` is accepted only on the routes §7 lists. `OPTIONS`
  on any path but `/metrics` is the CORS preflight: `204`, `Access-Control-Allow-Methods: GET, HEAD, POST, OPTIONS`,
  `Access-Control-Allow-Headers: *`, `Access-Control-Max-Age: 86400`. Any other method is `405`
  `{"error":"method_not_allowed"}`; a `POST` to a path §7 does not list is the same `405`.
- **Unknown paths** are `404` `{"error":"not_found"}`. A route whose feature is off (§2) is the same `404`, so a
  client cannot tell "off" from "never existed" and must not need to.
- **Every response** carries `Access-Control-Allow-Origin: *`, `X-Content-Type-Options: nosniff`,
  `Timing-Allow-Origin: *` and `Access-Control-Expose-Headers: Server-Timing, X-Den-Degraded, X-Den-Policy,
  Retry-After, ETag`. No route reads a cookie or a credential except `/metrics` (§9).
- **Errors** are JSON with `Cache-Control: no-store`: `{"error": <code>}` and, where the code has one, a
  `detail` string. §10 lists every code.
- **Busy.** A request atlas cannot admit right now is `503` with `Retry-After: 1` and
  `{"error":"overloaded","class":"cpu"|"body","detail":…}`. `cpu` is the ranking pool, `body` the pool that reads
  POST bodies. A client waits `Retry-After` and asks again.
- **Loading.** An answer that needs the indexes while they fail to load is `503` `{"error":"index_unavailable"}`
  with `Retry-After: 30`. A request that arrives while they are still loading waits for the load instead.
- **Conditional requests.** A cacheable `200` carries a strong `ETag` (the body's 64-bit FNV-1a and its length).
  `If-None-Match` with that tag is a `304`. JSON bodies are whole-only: they do not advertise byte ranges and
  ignore `Range`.
- **Shared caches.** A `public` answer carries `Cache-Tag: atlas`. One whose `Cache-Control` has an `s-maxage` (and
  is not shaped by runtime maturity providers, §4) also carries `CDN-Cache-Control: max-age=<s-maxage>[,
  stale-while-revalidate=<n>], stale-if-error=604800`.
- **`Server-Timing`** names phases and durations only: `justwatch;dur=`, `cache;desc=hit`, `cache;desc=stale`,
  `embed;dur=`, `load;dur=`, `lists;dur=`, `rank;dur=`, `kept;dur=`, `total;dur=`. A client may read it; it must
  not depend on any one phase being present.
- **`X-Request-Id`.** A caller may send one. Atlas keeps at most 32 characters of `[A-Za-z0-9_-]` from it for its
  request log and forwards it to den-embed on `POST /embed`. It never changes an answer.
- **Ids.** A title is `(type, tmdbId)`, `type` `movie` or `series` in paths and `{type, id}` objects. Movie and TV
  TMDB ids overlap; a client keys every per-title map on both.

## 2. Feature gates

An operator turns features on with atlas's environment. A route behind a gate that is off answers `404`
`{"error":"not_found"}` (the playground and title search also `404` their sub-routes).

| Gate | Routes it turns on | How a client learns it is on |
|---|---|---|
| (always) | `/`, `/configure`, `/health`, `/ready`, `/manifest.json`, `/dataset.json`, `/catalog/…` (provider rows), `/embed` (`503` without den-embed), `/metrics` (`404` without a token) | — |
| `INDEX_QUERIES` | `/index/*`, `/meta/…` for `tt` ids, `/recommend`, `/recommend/<scope>.json`, the catalog `genre` extra | `/dataset.json` `"queries": true`; the manifest's `meta` resource and `tt` in `idPrefixes` |
| `TITLE_SEARCH` | `/catalog/<type>/den-titles/search=<q>.json`, `/meta/…` for `tmdb:` ids | the manifest's `den-titles` catalogs |
| `TVMAZE` (on by default) | `/airing/tv/<tmdbId>`, `POST /airing` | the manifest's `denAttribution` credits TVmaze |
| den-embed configured (`EMBED_URL` or the local engine) | `POST /embed` answers; `/index/search.json` ranks | `/dataset.json` `"embed": true` |
| `PLAYGROUND` and `INDEX_QUERIES` | `/playground`, `/playground/*` | none: an operator tool, outside this contract |

## 3. The install config segment

A path may start with one per-install segment `<region>_<codes>`, the Stremio config-URL pattern:

- `region` is `auto` (any case) or a two-letter country code (uppercased). `auto` lets the client send a
  `country` catalog extra; a fixed country ignores it.
- `codes` are JustWatch provider short codes joined by `-` (for example `nfx-dnp`). Unknown codes are dropped and
  repeats kept once. An empty list is valid and means no provider rows.

Atlas strips the segment and routes on the rest, so `/<config>/manifest.json` and `/manifest.json` are the same
route. A first segment that does not parse as a config is not a config: the path is routed as written. The segment
shapes only `/manifest.json`, `/catalog/…` and the billboard's choice of service lists; every other route answers
the same with or without it.

## 4. Maturity policy parameters

Every discovery `GET` (`/catalog/…`, `/index/*`, `/recommend/<scope>.json`) accepts, in its query string:

| Parameter | Values | Refused with |
|---|---|---|
| `maximumAge` | integer `0`–`18` | `400` `maximumAge must be an integer from 0 to 18` |
| `unknownRatings` | `allow` or `block`; defaults to `block` when `maximumAge` is set | `400` `unknownRatings must be allow or block` |
| `region` | a two-letter ISO 3166-1 code, uppercased | `400` `region must be a two-letter ISO 3166-1 code` |
| `kidAudience` | `child` or `child-or-teen` | `400` `kidAudience must be child or child-or-teen` |

`POST /recommend` accepts the same four fields in its JSON body. Each refusal is `{"error":"bad_request",
"detail":…}`. A request with none of them is answered as before they existed. The policy is applied before
ranking, limiting and paging, takes part in the ETag, and an answer shaped by a policy carries `X-Den-Policy`
naming it, so a shared cache cannot hand one profile another's answer. A restricted answer that runtime maturity providers affected is cached
`public, max-age=300, s-maxage=300, stale-while-revalidate=300` and gets no `CDN-Cache-Control`.

## 5. Stremio routes

### 5.1 `GET /`, `GET /configure`

The configure page (HTML): pick a region and services, get the install URL. Not JSON; a client never parses it.

### 5.2 `GET /manifest.json`

A Stremio manifest. `Cache-Control: public, max-age=3600, stale-while-revalidate=600, stale-if-error=86400`.

- `id` `com.den.atlas`, `name` `Den Atlas`, `version` the release, `types` `["movie","series"]`,
  `behaviorHints` `{configurable: true, configurationRequired: false}`.
- `resources` is plain strings: `dataset` and `catalog` always, and `meta` when `INDEX_QUERIES` or `TITLE_SEARCH`
  is on. Never a mix of strings and objects.
- `idPrefixes` is exactly the ids `meta` answers: `tt` with `INDEX_QUERIES`, `tmdb:` when `meta` is declared, and
  `["tt"]` when there is no `meta`.
- `catalogs[]` are `{type, id, name, heading, extra?, denProviderId?, denProviderIds?}`. `heading` is a
  [headings-v1](headings-v1.md) heading whose `fallback` equals `name`. A provider row's `extra` declares, in order:
  `country` (optional, only when the install's region is `auto`), `skip` (optional), and `genre` (optional, with
  `options`, only with `INDEX_QUERIES`). `denProviderId` is the row's first TMDB watch-provider id and
  `denProviderIds` every id the service is known by; both are absent on the cross-provider row. With
  `TITLE_SEARCH`, one `den-titles` catalog per type declares a required `search` extra.
- `denAttribution[]` is `{text, link, url}` per source whose terms ask for credit ([attribution-v1](attribution-v1.md)).

### 5.3 `GET /catalog/<type>/<id>[/<extra>].json`

A provider row: `{"metas": [{id, type, name, poster?, moviedb_id?, imdb_id?, …}]}`. `extra` is Stremio's
`key=value&…` path extra:

- `skip=<n>`: the row from position `n`. An unreadable value is `0`. Past the end, `metas` is empty, which is how
  a client knows the row has ended.
- `country=<cc>`: used only by an `auto` install; an invalid code falls back to the operator's default country.
- `genre=<name>` (percent-encoded; with `INDEX_QUERIES` on): only the titles the labels or the Wikidata facts give
  that genre, applied before `skip`.

A JustWatch failure never answers `5xx`: the last good copy, or an empty row, is served with
`X-Den-Degraded: stale_catalog`. Fresh rows are `public, max-age=3600, stale-while-revalidate=86400,
stale-if-error=86400`; a stale or empty fallback is `public, max-age=60`. An `id` the install has no row for is
`404`.

**Title search** (`TITLE_SEARCH`): `GET /catalog/<movie|series>/den-titles/search=<q>.json` answers
`{"metas": [{id, type, name, moviedb_id, imdb_id?}]}`, the best 30. `id` (and `imdb_id`) is the IMDb id where the
store holds one, else `tmdb:<id>`. Until the first title index is built it answers `{"metas": []}` with
`Cache-Control: no-store` and `X-Den-Degraded: title_index_building`. A `type` other than `movie` or `series` is
`404`.

### 5.4 `GET /meta/<movie|series>/<id>.json`

Stremio's `meta` resource for `id` `tt…` (with `INDEX_QUERIES`) or `tmdb:<n>`: `{"meta": {id, type, name,
releaseInfo?, genres?, links?, runtime?, imdb_id?, moviedb_id}}`. `links` carries directors, writers, creators and
cast from Wikidata. There is no poster and no prose. A `tmdb:` id the store has no card for is named from Wikidata,
else from the title search; anything else is `404`, which a client answers from its other meta addons. Cached as a
dataset answer (§6).

## 6. The dataset resource and `/index/*`

### 6.1 `GET /dataset.json`

What the dataset is: `{datasetVersion, taxonomyVersion, embeddingModel, dims, count, quantization, embed?,
queries?, signature?, <name>Sha256…}`. `datasetVersion` is a content hash, not a semver; a client caching answers
keys on it, and a changed `embeddingModel` invalidates every query vector. `count` is the store's own row count.
`embed` and `queries` are present only as `true`. `signature` and the top-level `…Sha256` fields are the
producer's, verbatim. It names no files to download. `Cache-Control: public, max-age=300,
stale-while-revalidate=3600, stale-if-error=86400`, no `Last-Modified`. When the dataset did not load: `503`
`{"error":"dataset_unavailable","detail":…}` with `Retry-After: 30`.

### 6.2 `GET /index/*`

All behind `INDEX_QUERIES`. A path `/index/` does not recognise is `404`. Answers built from the dataset alone are
`public, max-age=300, s-maxage=2592000, stale-while-revalidate=86400`. A search that should have been ranked
through den-embed and was not is `public, max-age=300`, so the ranked answer replaces it.

| Route | Answer |
|---|---|
| `/index/schema.json` | atlas's self-description: fields, value vocabularies, coverage, `semantics`, `filter`, and `routes` (every public route with its parameters, defaults, limits and an example). The authority for field-level detail. |
| `/index/taxonomy.json` | `{schema, taxonomyVersion, subgenres, moods}`, label names only. |
| `/index/query.json?q=&type=&skip=&limit=` (+ `year_min`, `year_max`, `language`, `runtime_max`, `broadcaster`) | unified search: `{parse, people, hits, total, semantics, coverage, ignored, unknownValues?}`. 40 a page, at most 100. `total` is the retrieved pool, not a corpus count. |
| `/index/search.json?q=&type=` | semantic search alone: `{titles:[{type,id,score}], mean, sd}`, the 24 nearest. `503` `{"error":"embed_unavailable"}` (`Retry-After: 30`) without den-embed. |
| `/index/facets.json?q=` | `{facet, titles}`, at most 50; `facet` null when the words name no type, country, decade or year. |
| `/index/row/<type>.json` (alias `/index/plot/<type>.json`) | a browse row on plot-facet axes (`<axis>=<value>`), `mood`, `subgenre`, `skip`, `limit` (24, at most 100), optional `tilt.*`: `{titles, total, likely?, coverage, taste?}`. A field the row cannot serve is `400` `{"error":"unknown_field","field","detail","filter"}`, `filter` naming `/index/filter/<type>/titles.json`. |
| `/index/rows/<type>/<subgenre\|mood>/<label>.json?skip=&limit=` | `{ids, total, coverage}`, 24 a page, at most 100. |
| `/index/similar/<type>/<tmdbId>.json?skip=&limit=` | More Like This: `{ids, total, mixed:[{type,id}], mixedTotal}`, 20 a page, at most 200. |
| `/index/suggest/<type>/<tmdbId>.json?skip=&limit=` | You Might Also Like: `{mixed:[{type,id}], titles, total}`, 20 a page, at most 200. |
| `/index/neighbours/<type>/<tmdbId>.json?k=` | `{ids}`, 12 by default, at most 50. |
| `/index/franchise/<type>/<tmdbId>.json` | `{franchise|null, seed, members, total}`. |
| `/index/versions/<type>/<tmdbId>.json` | `{seed, versions, total}`. |
| `/index/title/<type>/<tmdbId>.json` | one title as the corpus describes it; a title with no card is `{type, id, indexed: false, minimumAge: null, maturityRatings: []}` (plus Wikidata names where held). |
| `/index/studios.json` | `{studios:[{id, name, movies, series}]}`. |
| `/index/studios/<type>/<tmdbId>.json` | `{studios:[{id, name}]}`. |
| `/index/awards.json` | `{ceremonies:[{id, name, movies, series, won:{movies, series}}]}`. |
| `/index/kids-home.json` | `{rows:[{id, title, heading, group, source}]}`. |
| `/index/filter/<movie\|series\|all>/counts.json?sel=` | `{total, kinds, coverage, ignored, unknownValues?, kindsUnavailable?, …}`. |
| `/index/filter/<movie\|series\|all>/titles.json?sel=&skip=&limit=` | `{titles, total, order, coverage, ignored, unknownValues?, kindsUnavailable?, …}`; 24 a page, at most 100, `skip` a multiple of `limit`. |
| `/index/filter/<movie\|series\|all>/values/<kind>.json?sel=&q=&limit=` | `{kind, mode, values, complete, ignored, …}`, at most 10. |
| `/index/filter/<movie\|series\|all>/people.json?sel=&traits=&order=&skip=&limit=` | `{people, total, order, orderUnavailable?, labels, coverage, ignored, …}`. |
| `/index/filter/<movie\|series\|all>/people/counts.json?sel=&traits=` | `{total, traits, traitCoverage, coverage, ignored, …}`. |
| `/index/filter/<movie\|series\|all>/people/values/<trait>.json?sel=&traits=&q=&limit=` | `{kind, mode, values, complete, denominator, …}`; `trait` one of `gender`, `citizenship`, `occupation`, `birthplace`, `birthcountry`. |

`<type>` is `movie` or `series`; any other value is `404`. `<tmdbId>` is a positive integer.

### 6.3 The filter routes' canonical form

`sel` is `[-]<kind>:<id>` items joined by `,`, AND-ed, an item OR-ing values of its kind with `|`. At most 16
values (a group counts each), and a query of at most 2,048 bytes. `/index/schema.json`'s `filter` object lists the
kinds, their modes and id formats.

Every request has one canonical URL. The canonical URL is answered `public` for an hour and revalidates by ETag.
Any other spelling is **answered, not redirected**: the same body, `Cache-Control: private, max-age=60`, and
`Content-Location` naming the canonical URL. A client that always builds the canonical form shares one cache entry
per question. A malformed item, an id its kind cannot read, a group of `like`/`fans`/`born` or of values resolving
to different kinds, a `skip` off a page boundary, too many values or too short a prefix is `400`
`{"error":"bad_request","detail":…}`.

[`vectors/atlas-filter-canonical-v1.json`](../vectors/atlas-filter-canonical-v1.json) is the case list: `cases`
pairs a URL with its canonical URL, and `refused` lists URLs answered `400`. It is atlas's own fixture
(`filter::tests::the_canonical_fixture_holds` checks atlas against it); a client's canonicaliser is held to the same
file.

A kind atlas does not know, or cannot answer now, is left out and named in `ignored`; a value its kind does not hold
is named in `unknownValues`. `kindsUnavailable` lists the kinds atlas should answer and cannot through a runtime
failure; such an answer carries `X-Den-Degraded: filter_kinds_unavailable` and is kept five minutes.

### 6.4 `POST /index/labels.json`, `/index/score.json`, `/index/suggest.json`

Bodies of at most 64 KiB (`400` `{"error":"bad_request"}` past that).

| Route | Body | Answer |
|---|---|---|
| `/index/labels.json` | `{titles:[{type,id}]}`, at most 500 | `{labels}`, each title's labels or null |
| `/index/score.json` | `{space?: "plot"\|"premise", liked, disliked, candidates}`, each at most 500 `{type,id}` | `{space, scores:[{taste, dislike}]}`, cosines clamped at 0 |
| `/index/suggest.json` | `{seeds (≤ 8), exclude?, limit?}` | `{perSeed:[{seed, ids, mixed}], pooled, pooledMixed}` |

A body atlas cannot read is `400` `{"error":"bad_request","detail":…}`. These answers are `no-store`.

## 7. Write-shaped routes (`POST`)

`POST` is accepted on exactly: `/embed`, `/index/labels.json`, `/index/score.json`, `/index/suggest.json`,
`/recommend`, `/airing`, and the playground's `/playground/import.json` (outside this contract). None of them
changes atlas's state; they are POSTs because their input is a body. A body that does not finish within 30 seconds
is `408` `{"error":"body_timeout","detail":…}`.

### 7.1 `POST /recommend`

Behind `INDEX_QUERIES`. Body at most 512 KiB: `{surface?, service?, now?, services?, library, owned, hide?,
candidates?, limit?, fresh?}` plus the §4 policy fields. `surface` is `home` (default), `movies` or `series`;
`library` is `[{type, id, weight, at?, hint?}]`; `limit` defaults to 40, at most 300. Answer: `{slides:[{type, id,
imdbId?, why}], unjudged, unjudgedCount, libraryUnjudged, pool, facts, scorer, datasetVersion}`, `no-store`. Each
`why.reason` is one of `similar`, `profile`, `people`, `franchise`, `arrived`, `recent`, `upcoming`, `timely`,
`quality`, `buzz`, or `null`. A body too large, unreadable or failing its checks is `400`
`{"error":"bad_request","detail":…}`.

### 7.2 `GET /recommend/<scope>.json?day=&skip=&fresh=`

Behind `INDEX_QUERIES`. The billboard for everyone, with no library. `scope` is `home`, `movies`, `series` or
`service/<id>` (a positive provider id); any other scope is `404`. `day` is `YYYY-MM-DD` (default today, UTC;
anything else is `400` `day is YYYY-MM-DD`), `skip` the slide to start at, `fresh=1` only new titles. Answer:
`{slides, next?, day, scorer, datasetVersion}`, 100 slides a page, `next` the `skip` of the page after and absent on
the last. Cached publicly until the day ends.

### 7.3 `GET /airing/tv/<tmdbId>[?imdb=tt…]` and `POST /airing`

Behind `TVMAZE`. The GET answers one series' release schedule: `{source: "tvmaze", status, service, next,
previous, upcoming, seasonPremiere}` (absent ones `null`), `public, max-age=<seconds>` with an ETag. `imdb` is a
hint used only when the dataset holds no IMDb id for the series. A `tmdbId` that is not a positive integer is `404`
`{"error":"not_found"}` (`no-store`). TVmaze having no show is a cacheable `404` `{"error":"not_found"}`; a first
lookup still running is `404` `{"error":"not_found","pending":true}` with `no-store`.

`POST /airing` with `{"series":[{tmdb, imdb?}]}` (at most 512; a body of at most 64 KiB) answers
`{"airing":[{tmdb, maxAge, airing|null} | {tmdb, pending: true}]}` in the order asked, duplicates once, `no-store`.
An unreadable body or more than 512 series is `400` `{"error":"bad_request"}`.

### 7.4 `POST /embed`

`{"text": …}` (at most 64 KiB) embedded by den-embed, returned verbatim: `{"vector": int8[dims], "dims", "model"}`,
`no-store`, with den-embed's own status and `Retry-After` when it gives one. Without den-embed: `503`
`{"error":"embed_unavailable","detail":…}`. No embed slot free within 2 s: `503` `{"error":"embed_busy",…}` with
`Retry-After: 2`. den-embed unreachable: `502` `{"error":"embed_upstream_failed"}`.

## 8. Health

- `GET /health` — always `200`, `no-store`: `{"status":"ok"}` or `{"status":"degraded","reason":…,"detail":…}`.
- `GET /ready` — the same body; `503` when the reason means a feature is off (`dataset_unavailable`,
  `facts_unusable`, `store_unusable`, `rows_unusable`, `votes_unusable`, `votes_pending`, `embed_unavailable`),
  else `200`. `stale_catalog` and `catalog_schema_suspect` stay `200`.

`reason` is one of, highest first (one reason at a time): `dataset_unavailable`, `stale_catalog`,
`catalog_schema_suspect`, `store_unusable`, `facts_unusable`, `rows_unusable`, `votes_unusable`, `votes_pending`,
`embed_unavailable`. A client must accept a reason it does not know and treat it as degraded.

### 8.1 `X-Den-Degraded`

An answer that is not the normal one names why, with the same slugs as `/health` where one fits. A normal answer
carries none. Atlas sends:

| Value | On | Meaning |
|---|---|---|
| `stale_catalog` | a provider row | the last good copy, or an empty row, after a failed JustWatch refresh |
| `title_index_building` | title search | the first title index is not built yet; `metas` is empty |
| `filter_kinds_unavailable` | `/index/filter/*` | a kind this atlas should answer is down; named in `kindsUnavailable` |

A client must accept an unknown value and treat the answer as usable but degraded.

## 9. `/metrics`

Prometheus text for `Authorization: Bearer <METRICS_TOKEN>`: `GET` renders it, `HEAD` sends the headers only, both
`no-store`. Another method, authorised, is `405` with `Allow: GET, HEAD`. Without a token configured, or with a
wrong one, every method is `404` `{"error":"not_found"}`, the same as an unknown path.

## 10. Error codes

| `error` | Status | Where |
|---|---|---|
| `not_found` | 404 | unknown path, feature off, unknown id; `pending: true` on a first airing lookup |
| `method_not_allowed` | 405 | a method a path does not take |
| `bad_request` | 400 | policy parameters, filter grammar, POST bodies, `day` |
| `unknown_field` | 400 | `/index/row` on a field it cannot serve |
| `body_timeout` | 408 | a POST body that did not finish within 30 s |
| `overloaded` | 503 + `Retry-After: 1` | admission (`class` `cpu` or `body`) |
| `index_unavailable` | 503 + `Retry-After: 30` | the indexes failed to load |
| `dataset_unavailable` | 503 + `Retry-After: 30` | `/dataset.json` without a dataset |
| `embed_unavailable` | 503 (+ `Retry-After: 30` on `/index/search.json`) | no den-embed |
| `embed_busy` | 503 + `Retry-After: 2` | `/embed` slots full |
| `embed_upstream_failed` | 502 | den-embed unreachable |
| `index_failed`, `search_failed` | 500 | an answer failed while being built |
| `unsafe_response` | 500 | the prose guard refused the body (§11) |

A client must treat an unknown `error` by its status.

## 11. The prose guard

Atlas serves derived data only. Every response whose body is, or may be, JSON (`application/json`, `text/json`, any
`+json` type, or no type) is parsed whole at the last HTTP boundary. If any object key, at any depth, normalises
(ASCII letters and digits only, lowercased) to one of `overview`, `summary`, `synopsis`, `description`, `plot`,
`plotsummary`, `tagline`, `storyline`, `premise`, `abstract`, `blurb`, `logline` or `review`, the response is
replaced with `500` `{"error":"unsafe_response","detail":…}`. A body that is not valid JSON, is larger than 2 MiB or
is a `206` byte range is refused the same way. `304`s and empty bodies pass.

Exactly two paths are exempt, by exact match after the config segment is removed: `/manifest.json` and
`/dataset.json` (both carry atlas's own `description`). A new route is guarded by default. A client therefore never
receives those keys from atlas and must not ask atlas for prose.

## 12. Versioning

`atlas-api/1` is this file. A change a v1 client could not survive (a removed route or field, a changed status, a
renamed error code or degraded reason) is `atlas-api-v2.md`. Adding a route, an optional parameter, a field, an
error code or a degraded reason is compatible: clients ignore what they do not know, as §8 and §10 require.
