# Edge API v1

The HTTP contract of den-edge's client-facing surfaces that no other den-spec file covers: the public client
configuration (`/config`), the profiles capability probe, guests and grants, the shared proxies and caches, and the
diagnostics beacons. **Contract version: `edge-api/1`.**

This file describes what den-edge serves; it does not change it. The machine-readable route table is
[`vectors/edge-api-v1.json`](../vectors/edge-api-v1.json); validate it against this file with
`python3 tools/validate_edge_api.py`.

Out of scope here, because a contract of their own already covers them: `/routes` ([routes-v1](routes-v1.md),
[routes-v2](routes-v2.md)), pairing ([pairing-v1](pairing-v1.md)), the inbox ([inbox-v1](inbox-v1.md)), the library
log ([library-v4](library-v4.md), [profiles-v1](profiles-v1.md)), play results ([play-results-v1](play-results-v1.md)),
wake controllers ([wake-controller-v1](wake-controller-v1.md)), receipts ([playback-receipts-v1](playback-receipts-v1.md),
[playback-receipts-v2](playback-receipts-v2.md)), the assistant connector ([assistant-v1](assistant-v1.md)), recovery
codes ([recovery-code](recovery-code.md)) and the addon relay's upstream contracts ([atlas-api-v1](atlas-api-v1.md),
[playback-sessions-v1](playback-sessions-v1.md), [read-resources-v1](read-resources-v1.md),
[hearth-jobs-v1](hearth-jobs-v1.md), [activity-events-v1](activity-events-v1.md)).

## 1. Conventions

- **Faces.** The `Host` header picks a face. A name in `TV_WEB_HOSTS` is **TV**, one in `WEB_HOSTS` **Web**, one in
  `API_HOSTS` **API**, and any other name (a LAN address, a tailnet name) **Both**. A malformed or duplicated `Host`
  is refused. Every route in this file answers on every face, except `/capabilities/profiles` (Web and TV only, §3),
  the guest relay facade (§4.4; the relay never answers on API) and `/device-log` (API and Both only, §6.3).
- **Methods.** Each route has a fixed method set (the route table's `methods`). `HEAD` is accepted wherever `GET` is.
  Any other method is `405` `{"error":"method_not_allowed"}`. An `OPTIONS` carrying `Access-Control-Request-Method`
  from a configured web origin (`WEB_ORIGINS`) gets the CORS preflight answer.
- **Body caps.** A declared body larger than the route's cap is refused before it is read: `413`
  `{"error":"payload_too_large"}`. The router's cap is 256 KiB unless a route below says otherwise; several handlers
  read a smaller cap of their own, and a body over it is answered as that handler states.
- **Errors** are JSON, `Cache-Control: no-store`, `{"error": <code>}` plus the extra members a code lists in §7.
- **Rate limits.** A refusal for rate is `429` `{"error":"rate_limited"}` with `Retry-After` in whole seconds, rounded
  up and never below `1`. Limits count per client address (the address a trusted proxy reports, else the peer's) in
  one-minute windows, unless a route states another key. A client waits `Retry-After` and asks again.
- **Upstream waits.** A proxy whose upstream asked it to wait, or whose daily budget is spent, answers `503` with
  `Retry-After` and a code naming the case (§5). This is a wait, not a failure.
- **`x-request-id`.** Every response carries one; a proxy forwards it upstream. It never changes an answer.
- **Credentials** used in this file:

  | Name | Header | Proves |
  |---|---|---|
  | member | `x-den-library-member: <id>:<token>` | membership of a household library on this den-edge (a library whose tier is not visitor) |
  | grant | `x-den-grant: <gid>:<secret>` | a live, redeemed guest grant (§4.1) |
  | own key | `x-api-key: <key>` | the caller's own upstream key on `/ratings` and `/warnings` (§5.2) |

  A member claim that does not prove membership is treated as no claim, except where a route below answers `401` or
  `403` for it.

## 2. `GET /config`

The TV's kill switch and update gate, and the public client configuration. No credential. Every face answers it with
the same bytes.

```json
{
  "minSupportedVersion": "0.1.0",
  "recommendedVersion": "0.1.0",
  "features": { "addonModule": true, "aiReco": false, "profiles": true },
  "simklClientId": "simkl-public-id",
  "mcpUrl": "https://den.example/mcp",
  "castOrigin": "https://cast.den.example"
}
```

| Member | Type | Presence |
|---|---|---|
| `minSupportedVersion` | version string | always |
| `recommendedVersion` | version string | always |
| `features.addonModule` | boolean | always |
| `features.aiReco` | boolean | always |
| `features.profiles` | boolean | only when the operator set it (`PROFILES_TV`); `false` is the rollback signal, `true` the switch-on, absent means unavailable |
| `simklClientId` | string | only when configured; absent means the client offers no SIMKL sign-in |
| `mcpUrl` | URL string | only while the assistant connector is on |
| `castOrigin` | origin string | only while casting is on |

The answer carries no address: addresses are `/routes`' business. A member that is unset is absent, never `null` or
empty. A client must ignore members it does not know.

**Caching.** `Cache-Control: no-cache`, `CDN-Cache-Control: max-age=60, stale-while-revalidate=600,
stale-if-error=604800`, `Cache-Tag: den-edge`, and a strong `ETag`. `If-None-Match` with that tag is `304` with an
empty body and the same four headers. A client reads it on every start.

## 3. `GET /capabilities/profiles`

Whether this web name offers profile households. No credential. Uncached: every answer is `Cache-Control: no-store`.

- On the **Web** and **TV** faces only. The request's host is compared, case-insensitively and ignoring a trailing
  `.` on the configured name, first with `PROFILES_PREVIEW_HOSTS`, then with `PROFILES_HOSTS`.
- A preview name answers `200` `{"enabled":true,"preview":true}`.
- A profiles name answers `200` `{"enabled":true}`. It also carries `x-den-born-households: 1` when den-edge runs with
  `NEW_LIBRARIES=visitors` (a browser with no TV may start its own household there). A preview answer never carries
  that header.
- Every other case, including every API and Both request, is `404` `{"error":"not_found"}`.

The body has exactly these shapes; a client reads `enabled` and `preview` and must not expect other members. What a
profile household is: [profiles-v1](profiles-v1.md).

## 4. Guests and grants

A library member (the **host**) invites a named guest. The guest's browser redeems an invite code once per device and
from then on proves itself with `x-den-grant`. The host's addon installs stay with den-edge (the **escrow**): the guest
reaches each lent addon through a virtual install, `/<addon>/~<gid>`, and never holds the host's config segment.

### 4.1 Identifiers and lifetimes

| Thing | Format | Lifetime |
|---|---|---|
| `gid` | 8 lowercase hex digits | the grant's |
| invite code | `<gid>.<22 base64url chars>` (16 random bytes, unpadded), at most 64 characters | until `codeExpiresAt` (default 14 days after it was minted, at most 90 days); a new code replaces the old one |
| device secret | 1–128 printable ASCII characters, no space, chosen by the device | the grant's; only its SHA-256 is stored |
| `secretHash` | unpadded base64url of the 32-byte SHA-256 of the device secret's UTF-8 bytes | — |
| `x-den-grant` | `<gid>:<secret>` | same-origin header only, never in a URL |
| device ticket | `<gid>.<22 base64url chars>`, at most 64 characters | 10 minutes, at most 3 outstanding per grant (minting a fourth drops the oldest); held in memory, so a restart forgets every ticket |
| times | integer milliseconds since the Unix epoch | — |

A grant's **status** is decided on every request from the clock:

1. `revoked` once the host revoked it, the guest left, or the host's library was removed.
2. `expired` once its expiry has passed. A redeemed grant expires at its access end; an unredeemed one at the earlier
   of its access end and `codeExpiresAt`.
3. `active` once any device redeemed it.
4. `invited` otherwise.

`invited` and `active` are **live**. The **access end** is `accessUntil` when set, else the first redeem plus
`accessDays` days, else none. The access clock starts at the first redeem and never restarts.

Ending a grant (revoked by host, left by guest, or host library removed) drops its device secrets, its escrow and the
guest's own Den install; the host still lists it as `revoked`. Ended records are deleted 30 days after they ended.

### 4.2 The host's routes

Every host route takes a member credential **for the library in the path** and is limited to 60 requests per address
per window. A missing, wrong, stale or visitor-tier member proof is `403` `{"error":"forbidden"}`.

| Route | Answer |
|---|---|
| `POST /lib/{id}/grants` | `201` `{gid, code, grant}`. `403` `new_libraries_closed` while den-edge runs with `NEW_LIBRARIES=open`. `409` `too_many_grants` past 10 live grants for this library, 100 records for it, or 200 records in all |
| `GET /lib/{id}/grants` | `200` `{grants: [grant…]}`, newest first (then by `gid`), ended ones included |
| `PUT /lib/{id}/grants/{gid}` | `200` `{grant}`. Any field of the create body. An extension can make an expired grant live again |
| `DELETE /lib/{id}/grants/{gid}` | `204`; the grant is ended |
| `POST /lib/{id}/grants/{gid}/code` | `200` `{code, devicesRaised, grant}`: a new invite code; the old one stops working. Body empty or `{codeExpiresAt?}` |

A `gid` that is not this library's, or (for `PUT` and `/code`) is revoked, is `404` `{"error":"not_found"}`. A body
field out of range, or a result that is not a whole grant, is `400` `{"error":"bad_request"}`.

**Create and update body.** Every member is optional on update; on create the result must be whole.

| Member | Rule |
|---|---|
| `name` | trimmed, 1–60 characters, no control, bidi-control or zero-width characters |
| `addons` | array of `den`, `scout`, `atlas`, `reel`, `subtitles`; repeats kept once |
| `installs` | object, addon → that addon's config segment: base64url characters only, 16–2048 characters (`den`: 16–21848). Installs for addons not in `addons` are dropped |
| `codeExpiresAt` | after now and at most 90 days ahead; default 14 days ahead |
| `accessDays` | 1–365, or `null` to clear. Setting it clears `accessUntil` |
| `accessUntil` | a time (after now on create), or `null` to clear. Setting it clears `accessDays`. Both non-null in one body is `400` |
| `devices` | 1–5, or `null` for no limit. Default 1 |

Whole means: a non-empty `name`, at least one addon, and an install for every addon.

**`POST …/code`.** When every device slot is taken, the limit rises by one so the new code can be used
(`devicesRaised: true`); at 5 full slots it is `409` `devices_full`. A grant whose access has ended is `409`
`access_ended`: extending it is a `PUT`.

**The grant object.**

| Member | Meaning |
|---|---|
| `gid`, `name`, `addons` | as above |
| `status` | `invited`, `active`, `expired` or `revoked` (§4.1) |
| `createdAt`, `codeExpiresAt`, `redeemedAt` | times; `redeemedAt` is `null` until the first redeem |
| `accessDays`, `accessUntil` | as set, or `null` |
| `expiresAt` | the access end (§4.1), or `null` |
| `devices` | the device limit, `null` for none |
| `deviceCount` | devices redeemed |
| `lastUsedAt` | the last authenticated guest request, or `null`. Held in memory: `null` again after a restart |
| `playsTotal`, `hoursTotal` | playback starts and whole hours played, ever |
| `playsThisMonth`, `hoursThisMonth` | the same for the current UTC month |
| `escrow` | lowercase hex SHA-256 of the JSON array `[[addon, install], …]` for the lent addons in the order `den`, `scout`, `atlas`, `reel`, `subtitles` (compact JSON, `""` for a missing install). The host compares it with its own installs to decide whether to rewrite a grant |
| `ownSettings` | whether the guest saved its own Den install (§4.3) |

### 4.3 The guest's routes

`expired` below means the request proved the secret of a grant whose access has ended: `410`
`{"error":"grant_expired","expiredAt":<time>}`. Every other credential failure (unknown gid, wrong secret, revoked)
is the same `404` `{"error":"not_found"}`, so a caller who did not prove a secret cannot tell expired from unknown.

| Route | Credential | Answer |
|---|---|---|
| `POST /grant/redeem` | invite code in the body | `200` redeemed answer + `supersedes` |
| `GET /grant/addons` | grant | `200` `{gid, name, expiresAt, addons, overrides}`; `410` expired |
| `DELETE /grant/{gid}` | grant for that `gid` (an expired one too) | `204`; the grant is ended |
| `POST /grant/library` | grant | `204` |
| `POST /grant/device-ticket` | grant | `200` `{ticket, expiresAt}`; `410` expired |
| `POST /grant/device` | ticket in the body | `200` redeemed answer |
| `PUT`/`DELETE /grant/den-install` | grant | `204` |
| `POST /grant/den-configure` | grant, member, or a form | `204` or `303`, with a setup cookie |

`POST /grant/usage` is not a client route: den-remux reports a guest session's seconds played there with a shared
secret (`x-den-edge-secret`), and every other caller gets `404`.

**`POST /grant/redeem`** `{"code", "secretHash", "held"?}`, at most 4096 bytes. 10 attempts per address per window,
counted before the body is read. Every reason a code fails is the one answer `404` `{"error":"invalid_code"}`:
a body that is too large or not JSON, a missing member, a `secretHash` that is not 32 bytes, a malformed or over-long
code, a wrong code, a grant that is not live, and — for a device not yet redeemed — a lapsed `codeExpiresAt` or a full
device list. A device that already redeemed is let in again whatever has changed since, so a lost answer can be
retried. `held` is an optional array of the `x-den-grant` values this browser already holds (the first 16 are read):
each that proves a live, redeemed grant of the same host lists that grant's `gid` in `supersedes`, and the new grant
takes over the guest's own Den install from it if it has none. The browser then leaves the superseded grants.

The **redeemed answer**:

```json
{ "gid": "0a1b2c3d", "name": "Sam", "addons": ["atlas", "reel", "den"], "expiresAt": null,
  "overrides": [], "supersedes": [] }
```

`addons` is the grant's list with `den` appended when den-edge has combined-Den playback on and the host lends a
`den` or `scout` install, or the guest saved its own. `overrides` is `["den"]` when the guest saved its own Den
install, else `[]`. `/grant/device` answers the same without `supersedes`.

**`GET /grant/addons`** answers `addons` as an object, addon → its virtual install path (`"/atlas/~0a1b2c3d"`), with
`"den": "/den/~<gid>"` added under the same condition as above. 300 requests per address per window.

**`POST /grant/library`** `{"id", "tokenHash"}` reserves the one synced library this grant may start: `id` is the
library id (16–128 hex digits), `tokenHash` the unpadded base64url of the 32-byte SHA-256 of that library's write
token. The grant must be live and redeemed (else `404`). The same pair again is `204`; any other library, or an id
another grant reserved, is `403` `{"error":"new_libraries_closed"}`. A malformed body is `400` `bad_request`. That
library's first write with the matching token then starts it, and it stays the guest's after the grant ends. 20
requests per address per window, shared with `/grant/device-ticket`.

**`POST /grant/device`** `{"ticket", "secretHash"}` admits one more device of a live, redeemed grant without the
invite code. Every reason a ticket fails is `404` `{"error":"invalid_ticket"}`. With no free slot it is `409`
`{"error":"devices_full","name":<grant name>}` and the ticket is kept, so it can be retried after the host raises the
limit. The ticket is spent once the device is stored. 10 requests per address per window.

**`/grant/den-install`** exists only while combined-Den playback is on (otherwise `404`). `PUT` takes
`Content-Type: application/json` (else `415` `unsupported_media_type`) and exactly `{"install": <segment>}`, the
guest's own sealed Den config segment (base64url, 16–21848 characters; else `400`). `DELETE` clears it. The grant must
be live and redeemed (else `404`). den-edge stores the segment as given and never opens it.

**`POST /grant/den-configure`** opens Hearth's configure page for the guest's own Den install, or the member's. It
exists only while combined-Den playback is on. The proof is an `x-den-grant` header, else an
`x-den-library-member` header, else a form body (`application/x-www-form-urlencoded`, at most 4096 bytes, exactly
one field: `grant=<gid>:<secret>` or `member=<id>:<token>`). A header proof answers `204`; a form answers `303` with
`Location: /den/~<gid>/configure` (guest) or `/den/configure` (member). Either sets one cookie, `Max-Age=900; HttpOnly;
Secure; SameSite=Strict`:

- guest: `den_guest_configure=<gid>.<secret>; Path=/den/~<gid>`
- member: `den_member_configure=<id>:<token>; Path=/den`

A member proof needs a household member and `NEW_LIBRARIES` other than `open`. Any failed proof is `404`; a proved
but expired grant `410`. 300 requests per address per window. The cookie is honoured only by the configure routes of
§4.4 (and Hearth's owner setup routes for the member cookie), never as general guest credentials.

### 4.4 The relay facade `/<addon>/~<gid>/…`

On Web, TV and Both, a path whose second segment is `~<gid>` reaches the host's install of that addon with the
request's `x-den-grant`. den-edge replaces `~<gid>` with the escrowed segment, and in the answer replaces the host's
segments with `~<gid>`, except in `atlas` answers.

- **Refusals.** Every refusal is `404` `{"error":"not_found"}`: a malformed path (a `~` that appears only after
  decoding, a gid that is not 8 hex digits, a `.`/`..` segment or an encoded `/`, `\` or NUL after it), no credential,
  a credential that does not match the path's gid, an addon the grant does not lend, a path not in the allowlist
  below, a media path, or a `debug` query parameter. An expired grant is `410` `grant_expired`.
- **Rate.** 600 requests per address per minute, then 300 per grant per minute. A relay with no capacity left answers
  `503` `{"error":"relay_busy"}` with `Retry-After`.
- **Allowlist** (the path after `~<gid>`; `GET` includes `HEAD`):

  | Addon | Allowed |
  |---|---|
  | every one | `GET /manifest.json` |
  | `atlas` | `GET` under `/index`, `/catalog`, `/airing`, and `/labels.json`, `/vectors.bin`, `/meta.json`; `GET`/`POST` under `/recommend`; `POST /airing` |
  | `reel` | `GET` under `/meta` |
  | `subtitles` | `GET` under `/subtitle` |
  | `scout` | `POST /availability` |
  | `den` | `GET /configure`, `/configure/`, `/config-key`; the playback-sessions, read-resources, activity (`settings`, `events`) and jobs routes those contracts define; `POST /availability`, `/validate`; `GET` under `/stream`, `/subtitle`, `/subtitles`, `/_sidecar`, `/meta`; `PUT /config` (the same as `PUT /grant/den-install`) |

- **Manifest.** A guest's `/manifest.json` has every member whose name, ignoring case, `_` and `-`, is `deninstallid`,
  `iid`, `debrid`, `account`, `accounts`, `credentials`, `auth`, `authorization` or `cookie`, or ends in `token`,
  `tokens`, `key`, `keys`, `secret`, `secrets` or `password`, removed at every depth. Every config segment in its
  strings is replaced by `~`, and the names of debrid services are replaced by `debrid`.
- **`/den/~<gid>`** is the guest's Den overlay: it serves the guest's own install when one is saved, else the host's
  lent `den` or `scout` install, and exists only while combined-Den playback is on. `/configure`, `/configure/`,
  `/config-key`, `/validate` and `/config` also accept the `den_guest_configure` cookie as the credential.

## 5. Shared proxies and caches

Each proxy answers from what den-edge keeps on disk, and only some callers may make it ask the upstream. Every proxy
route takes `GET` (and `HEAD`) only; any other method is `405`. A kept answer carries a strong `ETag` and is `304` to
a matching `If-None-Match`. None of these answers carries `CDN-Cache-Control` or `Cache-Tag`.

Each answer names how it was served in a header (`x-den-tmdb`, `x-den-ratings`, `x-den-warnings`, `x-den-skipdb`):
`hit` (kept, fresh), `stale` (kept, past freshness, being asked again behind it), `miss` (just asked),
`revalidated` (TMDB only: kept, confirmed unchanged by the upstream), and on SkipDB `detected`, `none` and
`unavailable` (§5.4). A client must accept a value it does not know.

### 5.1 `GET /tmdb/3/…` and `POST /tmdb/warm`

TMDB's v3 API with the household's `TMDB_KEY`. Without that key every `/tmdb/` route is `404`
`{"error":"tmdb_proxy_off"}`. Any `api_key` or `session_id` the caller sends is discarded.

**Allowed paths** (anything else is `404` `not_found`): characters `[A-Za-z0-9/._-]` only, no `..` or `//`, starting
`/3/` and then either

- `search`, `discover`, `trending`, `find`, `genre`, `watch` or `configuration`, and anything after it; or
- `movie`, `tv`, `person` or `collection`, then a numeric id (or, except for `collection`, one of `popular`,
  `top_rated`, `now_playing`, `upcoming`, `airing_today`, `on_the_air`, `latest`, `changes`), then nothing, one of
  `credits`, `aggregate_credits`, `combined_credits`, `external_ids`, `videos`, `images`, `keywords`,
  `recommendations`, `similar`, `release_dates`, `content_ratings`, `translations`, or `watch/providers`,
  `season/<n>`, `season/<n>/episode/<n>`.

**Answer.** TMDB's JSON as TMDB sent it, `200`. Cache-Control is `public, max-age=<seconds left>` for a settled
record and `public, max-age=<seconds left>, stale-while-revalidate=3600, stale-if-error=86400` for anything else; a
`stale` answer is `public, max-age=60`. Fresh for: a search, 1 hour; a title's or person's own record, its credits,
external ids, keywords, combined credits and a season, 180 days (six hours instead for an unfinished series, an
unreleased or recently released film, a season still airing, or a record asked with `append_to_response` naming
`watch/providers`, `recommendations` or `videos`); anything else, 6 hours. Nothing is kept past 180 days. A body of
1 KiB or more is gzipped for a caller that accepts gzip (`Vary: accept-encoding`, the `ETag` gains `-gzip` inside its
quotes). `Last-Modified` is when the answer was kept.

**Who may cause an upstream question.** Anyone, within 120 cold questions per address per minute; a household member
past that gets 600. Kept answers are never counted.

| Status | Code | When |
|---|---|---|
| `404` | `not_found` | TMDB has no such thing (believed for 6 hours), or the path is not allowed |
| `429` | `rate_limited` | this address's allowance is spent |
| `503` | `tmdb_rate_limited` | TMDB asked den-edge to wait; `Retry-After` is TMDB's (10 s when it names none), and applies to every question on that key |
| `503` | `tmdb_budget_spent` | the daily ceiling (`TMDB_DAILY_MAX`) is spent; `Retry-After` runs to the next UTC midnight |
| `503` | `tmdb_busy` | den-edge could not build the answer right now |
| `502` | `tmdb_unreachable`, `tmdb_refused`, `tmdb_answer_unreadable`, `tmdb_answer_too_large` | TMDB failed, refused (any status but 404 and 429) or sent an unreadable or over-4 MiB answer |
| `504` | `tmdb_timeout` | TMDB took more than 15 s |

`POST /tmdb/warm` opens den-edge's connection to TMDB ahead of a search and answers `204` (`no-store`) at once. It
spends nothing.

### 5.2 `GET /ratings/imdb/<tt>` and `GET /ratings/check`

OMDb ratings with the household's `OMDB_KEY`. `<tt>` is `tt` and 1–10 digits; anything else is `404` `not_found`. 60
requests per address per minute.

**Answer** `200`: OMDb's own members `Response`, `imdbRating`, `imdbVotes`, `Awards` and `Ratings` (those present),
nothing else. Fresh for 30 days (`public, max-age` = the time left, at most a day); past that served `stale`
(`public, max-age=60`) for up to 180 days while it is asked again behind the answer. "No such title" is `404`
`not_found` with `Cache-Control: public, max-age=3600`, believed for 7 days.

**Who may cause an upstream question:** a caller with its own key (`x-api-key`, 1–256 printable ASCII characters;
anything else in that header is `400` `bad_key`), or a household member with the household key. Anyone else with
nothing kept is `404` `{"error":"not_cached"}`.

`GET /ratings/check` validates the caller's own key: `204` when it works, `401` `no_key` without one, `401`
`key_refused` when OMDb refuses it.

Other refusals: `503` `ratings_budget_spent` (the household key's daily ceiling, `OMDB_DAILY_MAX`) and `503`
`ratings_rate_limited` (OMDb's own limit), both with `Retry-After` to the next UTC midnight; `401` `key_refused` (the
caller's own key refused); `502` `ratings_unreachable`, `ratings_refused`, `ratings_answer_unreadable`; `504`
`ratings_timeout`; `404` `ratings_off` when den-edge has no upstream client.

### 5.3 `GET /warnings/imdb/<tt>` and `GET /warnings/check`

doesthedogdie content warnings with the household's `DOESTHEDOGDIE_KEY`. `<tt>` as in §5.2. 60 requests per address
per minute. A caller that is none of a household member, a holder of a live grant (`x-den-grant`) or a caller with
its own `x-api-key` is also held to a browsing pace: a burst of 40 titles, then 30 a minute (`429` `rate_limited`).

**Answer** `200`:

```json
{ "id": 10752, "warnings": [
  { "id": 153, "name": "a dog dies", "category": "Animal", "spoiler": false, "yes": 12, "no": 1 }
] }
```

`category` may be `null`. Every answer is `private`: fresh for 30 days, `private, max-age` = the time left (at most a
day), plus `stale-while-revalidate` for up to one more day while time is left; an answer that could not be joined
with the topic table is `private, max-age=60` and not kept. Nothing is served past 30 days. "No such title" is `404`
`not_found`, `private, max-age=3600`, believed for 7 days.

Upstream questions and `not_cached` as in §5.2. `GET /warnings/check` validates the caller's own key: `204`, or `401`
`no_key`, or the refusal below. Other refusals: `503` `warnings_resting` (the household key rested near the monthly
allowance) and `503` `warnings_busy` (upstream questions per key per minute), with `Retry-After`; `503`
`warnings_rate_limited`; `502` `warnings_unreachable`, `warnings_refused`, `warnings_answer_unreadable`,
`warnings_answer_too_large`; `504` `warnings_timeout`; `404` `warnings_off`.

### 5.4 `GET /skipdb/<tt>[/<season>/<episode>][?duration=<secs>]`

SkipDB skip segments. No key and no credential: every caller may cause a lookup. 60 requests per address per minute.
`season` and `episode` are integers; `duration` is the playing release's runtime in whole seconds. A `duration` that
is not an integer makes the whole request `404` `not_found`; one that is `0` or over 86400 is ignored. Answers are
kept per title, episode and duration.

**Answer** `200`: SkipDB's JSON as SkipDB sent it, when its `segments` object names at least one non-null segment.
Fresh for 7 days (`public, max-age` = the time left, at most a day); past that, while SkipDB cannot answer, served
`stale` (`public, max-age=60`) for up to 90 days. Nothing found is `404` `not_found` (`public, max-age=3600`, believed
a day).

**Detected segments.** For an episode SkipDB has nothing for, or cannot be asked about right now (`503`), den-edge
asks den-remux's own detection. Found, it answers `200` with `x-den-skipdb: detected`,
`Cache-Control: public, max-age=3600`, in SkipDB's shape:

```json
{ "segments": {
  "intro": { "start_ms": 60000, "end_ms": 150500, "match": "detected", "confidence": 0.9 },
  "recap": null,
  "outro": null,
  "preview": null } }
```

`confidence` is `0.9` when `duration` is within 2 s of the scanned runtime and `0.6` otherwise (credits are then
shifted by the difference, and a shifted segment past the end is dropped). Not found, the `404` gets
`Cache-Control: public, max-age=30`, and `x-den-skipdb: none` (scanned, nothing found) or `unavailable` (detection
cannot answer); with neither header a scan may still answer, so a client may ask again.

Other refusals: `503` `skipdb_busy` (10 upstream questions per address, 30 in all, per minute) and `503`
`skipdb_rate_limited` (SkipDB's own, with its `Retry-After`, 60 s when it names none), with `Retry-After`; `502`
`skipdb_unreachable`, `skipdb_refused`, `skipdb_answer_unreadable`; `504` `skipdb_timeout`; `404` `skipdb_off`.

### 5.5 `PUT /metadata/title` and `POST /metadata/title/query`

Title metadata observed by household clients, kept per title and source, each field with the server time it was
observed. den-edge also records what the TMDB answers it fetches say (§5.1), as source `tmdb`. Both routes allow 60
requests per address per minute; a household member past that gets 600. Body cap 32 KiB (a larger one is `413`, one
that is not JSON `400` `bad_request`).

A title is `{"type": "movie"|"tv", "id": <TMDB id, 1–4294967295>}`.

**`PUT /metadata/title`** needs a household member (else `401` `{"error":"member_required"}`):

```json
{ "entries": [
  { "type": "movie", "id": 550, "source": "tmdb",
    "fields": { "rating": 8.4, "voteCount": 31000, "posterPath": "/poster-a.jpg" } }
] }
```

1–100 entries. `source` is `tmdb` or `justwatch-imdb`. `fields` has at least one of `rating` (finite, above 0, at
most 10), `voteCount` (integer) and `posterPath` (`/` then `[A-Za-z0-9._/-]`, at most 256 characters, no `..`). A
`justwatch-imdb` entry carries `rating` only. Unknown members anywhere are refused. Any invalid entry is `400`
`{"error":"invalid_metadata"}` for the whole batch. Each field is merged into what is kept for its title and source,
stamped with the server's time; the batch commits whole. `204` on success; `503` `metadata_store_unavailable` when no
store is configured; `507` `storage_full`; `500` `metadata_store_failed`.

**`POST /metadata/title/query`** `{"titles": [title…]}` with 1–200 titles (else, or with unknown members, `400`
`{"error":"invalid_metadata_query"}`) answers `200`:

```json
{ "entries": [
  { "type": "movie", "id": 550, "source": "tmdb",
    "fields": { "rating": { "value": 8.4, "observedAt": 1767225600000 },
                "voteCount": { "value": 31000, "observedAt": 1767225600000 } } }
] }
```

One entry per title and source that has a field left, in the order asked, `tmdb` before `justwatch-imdb`. A field
older than 180 days is left out. With no store configured the answer is `200` `{"entries":[]}`; a store failure is
`500` `metadata_store_failed`.

## 6. Diagnostics beacons

Fire-and-forget reports from clients, answered `204` with no body and `Cache-Control: no-store`. They write den-edge's
request log only, never its store. Every field is a closed enum, a bounded number or a shape-checked short string;
none carries a title, URL, token or library id. Identity fields (TMDB id, media type, season, episode, release name and
size, track indexes and languages) are accepted on `/playback/startup`, `/playback/outcome` and `/playback/cast`, and
reach the log only while the operator allows it (`LOG_IDENTITY`).

### 6.1 Common rules

- `POST`, JSON body, router cap 2048 bytes (`413` past it).
- Rate: 20 reports per address per minute per route (`429` `rate_limited`), except `/performance/event` (below).
- A body that is not JSON is `400` `bad_request`. A body that does not parse as the route's report is `400`
  `{"error":"invalid_report"}` (`/playback/startup`: `invalid_startup_report`).
- **Unknown members.** `/diagnostics/failure`, `/performance/event` and `/playback/route` refuse a report with an
  unknown top-level member (`400`). `/playback/startup`, `/playback/page-error`, `/playback/load`,
  `/playback/outcome` and `/playback/cast` ignore unknown top-level members. A client must send only the members
  below.

### 6.2 Routes

The required members of each report; every other member den-edge accepts is optional. The enum values are den-edge's
own and grow with its releases; a client sends what its den-edge release accepts.

| Route | Required members |
|---|---|
| `/diagnostics/failure` | `platform`, `operation`, `kind`, `outcome`, `correlation` (16–64 lowercase hex digits, or a lowercase UUID) |
| `/playback/startup` | `sessionMs`, `firstSegmentMs`, `firstFrameMs`, `size`, `codec`, `transcoded`, `player`, `route` |
| `/playback/page-error` | `kind`, `module`, `route` |
| `/playback/load` | `route`, `device`, `engine`, `workers` |
| `/playback/outcome` | `engine`, `route`, `stallCount`, `stalledMs`, `endReason`, `secondsPlayed` |
| `/playback/route` | `event` |
| `/playback/cast` | `kind`, `reached` |
| `/performance/event` | `platform`, `journey`, `stage`, `memory` |

`/diagnostics/failure`: one identical report (the same members other than `correlation` and `attempt`) per address
per minute reaches the log; a duplicate is still `204`. Its full schema is den-edge's
`contracts/failure-report-schema-v2.json`.

`/playback/startup` reads at most 1024 bytes of body itself; a larger body that passed the router's 2048 is `413`.

`/performance/event` allows 240 requests per address per minute before parsing and 60 accepted reports per address per
minute after it; an invalid report does not spend the second allowance.

A `release` member, where accepted, is 1–64 characters of lowercase hex digits, digits, `.`, `-` and `+`; any other
value makes the report invalid.

### 6.3 `POST /device-log`

A personal build's redacted log batch, forwarded to the operator's collector. Answers on the API and Both faces only.
It exists only when den-edge has a collector and a token configured, and needs `Authorization: Bearer <token>` equal
to that token; in every other case it is `404` `not_found`, as an unknown path. Body: plain text, at most 1,000,000
bytes (`413`). 240 requests per address per minute. `204` once the collector accepted it, `502` when the collector
refused or could not be reached, `504` past 5 s.

## 7. Error codes

| Code | Status | Section |
|---|---|---|
| `not_found` | 404 | everywhere |
| `method_not_allowed` | 405 | everywhere |
| `payload_too_large` | 413 | everywhere |
| `bad_request` | 400 | §4, §5, §6 |
| `rate_limited` | 429 | everywhere |
| `forbidden` | 403 | §4.2 |
| `new_libraries_closed` | 403 | §4.2, §4.3 |
| `too_many_grants` | 409 | §4.2 |
| `access_ended` | 409 | §4.2 |
| `devices_full` | 409 | §4.2, §4.3 (`name` member on `/grant/device`) |
| `invalid_code` | 404 | §4.3 |
| `invalid_ticket` | 404 | §4.3 |
| `grant_expired` | 410 | §4.3, §4.4 (`expiredAt` member) |
| `unsupported_media_type` | 415 | §4.3 |
| `relay_busy` | 503 | §4.4 |
| `tmdb_proxy_off` | 404 | §5.1 |
| `tmdb_rate_limited`, `tmdb_budget_spent`, `tmdb_busy` | 503 | §5.1 |
| `tmdb_unreachable`, `tmdb_refused`, `tmdb_answer_unreadable`, `tmdb_answer_too_large` | 502 | §5.1 |
| `tmdb_timeout` | 504 | §5.1 |
| `not_cached` | 404 | §5.2, §5.3 |
| `bad_key` | 400 | §5.2, §5.3 |
| `no_key`, `key_refused` | 401 | §5.2, §5.3 |
| `ratings_off` | 404 | §5.2 |
| `ratings_budget_spent`, `ratings_rate_limited` | 503 | §5.2 |
| `ratings_unreachable`, `ratings_refused`, `ratings_answer_unreadable` | 502 | §5.2 |
| `ratings_timeout` | 504 | §5.2 |
| `warnings_off` | 404 | §5.3 |
| `warnings_resting`, `warnings_busy`, `warnings_rate_limited` | 503 | §5.3 |
| `warnings_unreachable`, `warnings_refused`, `warnings_answer_unreadable`, `warnings_answer_too_large` | 502 | §5.3 |
| `warnings_timeout` | 504 | §5.3 |
| `skipdb_off` | 404 | §5.4 |
| `skipdb_busy`, `skipdb_rate_limited` | 503 | §5.4 |
| `skipdb_unreachable`, `skipdb_refused`, `skipdb_answer_unreadable` | 502 | §5.4 |
| `skipdb_timeout` | 504 | §5.4 |
| `member_required` | 401 | §5.5 |
| `invalid_metadata`, `invalid_metadata_query` | 400 | §5.5 |
| `metadata_store_unavailable` | 503 | §5.5 |
| `storage_full` | 507 | §4, §5.5 |
| `metadata_store_failed` | 500 | §5.5 |
| `internal_error` | 500 | §4 |
| `invalid_report`, `invalid_startup_report` | 400 | §6 |

A store failure on a grant route is `500` `{"error":"internal_error"}`, or `507` `{"error":"storage_full"}` when the
disk is full.

## 8. Versioning

`edge-api/1` is this file. A change that removes a route, a member or a status a client may rely on, or changes a
member's type or meaning, is a new version file. Adding an optional member, a route, an error code, an enum value or
a header is not, and a client must tolerate each.
