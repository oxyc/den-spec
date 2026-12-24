# Hearth install config v1

How a Hearth addon URL carries its install's configuration, what identifies and revokes an install, how a stream
list's play URLs (play tickets) work, and what a leaked URL or ticket grants. **Contract version:
`hearth-install-config/1`.**

This file describes what den-hearth serves; it does not change it. It covers the combined Den addon mounted at
`/den` and, where they share it, the standalone Scout, Subtitles and Reel addons, which read the same config segment.
What each service does with its own member of a config (ranking, subtitle search, trailers) is out of scope; so are
the manifest's extension fields ([capabilities-v1](capabilities-v1.md), [attribution-v1](attribution-v1.md)) and
the address a client reaches Hearth on ([routes-v1](routes-v1.md)).

Examples use `https://hearth.example` as the node's public origin.

## 1. The config segment

An installed addon URL is `<base>/<segment>/manifest.json`, and every resource of that install follows the same
segment (`<base>/<segment>/stream/movie/tt0000001.json`). For the Den addon `<base>` is `<origin>/den`.

```text
segment = base64url( 0x01 ‖ crypto_box_seal(recipient_pub, config_json) )   sealing on
segment = base64url( config_json )                                         sealing off (plaintext)
```

- `crypto_box_seal` is libsodium's anonymous sealed box to an X25519 public key: `ephemeral_pub (32) ‖ box`.
- The first decoded byte tells the forms apart: `0x01` is sealed; a plaintext config is a JSON object, so its first
  byte is `{` (0x7b).
- base64url uses the URL-safe alphabet. A server accepts the segment with or without `=` padding, with non-zero
  trailing bits, and with line breaks removed; a client sends it unpadded.
- A client seals to the public key `GET <base>/config-key` returns (§3). The server opens with every private key of
  its keyring in order (current first, then prior keys), so installs sealed to a rotated-out key keep opening while
  that key stays in the ring.
- Scout refuses a segment longer than **16,384 characters** before decoding it; so is a play ticket (§6).

Opening fails closed:

| Segment | Server has a key | Result |
|---|---|---|
| sealed | no | refused |
| sealed | yes, none of its keys opens it | refused |
| sealed | yes, a key opens it | read |
| plaintext | yes | refused |
| plaintext | no | read |

With a key set a plaintext config is never accepted: the public key is public, so anyone could mint a plaintext one,
and refusing it is what makes every working install one the configure page issued.

## 2. The config JSON

### 2.1 The Den addon's config

```json
{"iid": "AAAAAAAAAAAAAAAAAAAAAA", "ep": 0, "scout": {}, "subs": {}, "reel": {}, "addons": []}
```

| Key | Type | Meaning |
|---|---|---|
| `iid` | string, optional | The install id (§4). Present but malformed: the config is refused. |
| `ep` | integer, optional | The epoch the install was minted under (§4), `0` to `2147483647`. Absent reads as `0`. Present but not a non-negative integer in range: refused. |
| `scout` | object, optional | Scout's member: streams (§2.2). |
| `subs` | object, optional | Subtitles' member. |
| `reel` | object, optional | Reel's member: trailers. |
| `addons` | array, optional | Generic addons the install reads, each `{"authority": "<32 lowercase hex>", "url": "<addon URL>"}`. |

- The config must be a JSON object holding **at least one member or one addon**, or it is refused.
- Each member present must be a config its service accepts, or the whole config is refused. A member is read as
  that service's own config with the top-level `iid` and `ep` copied in; any `iid` or `ep` inside a member, in any
  letter case, is dropped first. A member cannot name an install of its own.
- An `addons` entry is refused (and with it the config) when `authority` is not exactly 32 lowercase hex characters,
  `url` is not an addon URL Scout accepts, or two entries share an authority. A `url` is whatever the user pasted
  and may carry that addon's own credentials.
- A request for a resource whose member the config lacks is refused like an unreadable config (§5).
- A config segment for a service's standalone addon has no members: it is that service's config at the top level,
  with `iid` and `ep` beside its own keys. A standalone segment does not open as a Den config, nor the reverse.

### 2.2 Scout's member

Keys are matched case-insensitively. Unknown keys are ignored.

| Key | Type | Meaning |
|---|---|---|
| `debrid` | array of `{"service", "token"}` | Debrid accounts in preference order. `service` is one Scout knows; `token` 1 to 512 characters. An entry with an unknown service or an empty or longer token is skipped. Two accounts for the same service: the config is refused. At most 8 are read. |
| `indexers` | array of strings | Indexer names the household chose. Absent: the operator's defaults. Present (even empty): the household's choice. |
| `sources` | array of strings | The household's own stream-addon URLs. |
| `filters` | object | `excludeCam` (default `true`), `resolutions`, `preferResolution` (each of `2160p`, `1080p`, `720p`, `480p`), `hdrOnly`, `minSeeders`, `maxSizeGB`, `excludeRegex`. |
| `cachedOnly` | boolean | Default `false`. |
| `resultCap` | number | Results per list, rounded and clamped to 1–50. Default 20. |
| `scope` | string, optional | Absent: the full config. `availability`: the read-only scope (§5.2). Any other value: refused. |

A Scout member with neither a usable debrid account nor a source is refused.

## 3. `GET <base>/config-key`

What a client seals to, and the epoch it stamps into a new install. Public, no credential.

| Case | Answer |
|---|---|
| Sealing on | `200 {"key": "<standard base64 of the current X25519 public key>", "epoch": <n>}`, `Cache-Control: public, max-age=300` |
| Sealing off | `404 {"error": "no_key", "epoch": <n>}`, `Cache-Control: no-store` |
| The server's key is set but malformed | `503 {"error": "config_key_invalid"}`, `Cache-Control: no-store`, `Retry-After: 60` |

`key` uses the standard base64 alphabet with padding (44 characters). `epoch` is the server's current minimum epoch
(§4). The Den addon's key is its own (or derived from Scout's, never equal to it unless an operator sets it so). Play
tickets of the Den addon and of standalone Scout never open on each other's routes, even under one key; their configs
are told apart by their shape (§2.1).

## 4. Install id and epoch

- **Install id (`iid`)**: 16 random bytes, base64url without padding, exactly **22 characters**. Decoding is strict:
  no padding and no non-zero trailing bits, so the last character is one of `A`, `Q`, `g`, `w` and each id has
  exactly one spelling. A client mints it once per install (the configure page uses the browser's random source).
- **Epoch (`ep`)**: the value `/config-key` reported when the install was minted, so a new link is never born
  revoked. Integer, `0` to `2147483647`.
- A configured install's manifest carries its id as `denInstallId` (§5.1). A client shows it so the household can
  revoke one link. An admitted install's id is never logged by the server; a revoked one is logged cut to its first
  six characters.

## 5. Admission and refusal

Every route that takes a config segment, and every play ticket (§6), is admitted by the same checks, in this order:

1. The segment opens (§1) and the config is valid (§2). Otherwise refused.
2. **Named revocation**: the `iid` is on the server's revoked list. Refused.
3. **Epoch**: `ep` is below the server's minimum epoch. Refused.
4. **Required id**: the server requires install ids and the config has none. Refused, except for a config with a
   `scope` (§5.2) on a resource route, since a scoped config is minted apart from the install and may carry no id.

Every refusal reason gets the same answer on the wire; only the server's log says which. Rotating the sealing key is
not revocation: prior keys keep old links opening on purpose.

| Answer | When |
|---|---|
| `400 {"error": "bad_config"}`, `Cache-Control: no-store` | The segment is refused for any reason above. |
| `503 {"error": "config_key_invalid"}`, `Retry-After: 60` | The server's key is set but malformed: every config and ticket is refused until an operator fixes it. `/health` reports `"status": "degraded", "reason": "config_key_invalid"`. |
| `403 {"error": "out_of_scope"}` | A scoped config on a route outside its scope (§5.2). |

A client that gets `400 bad_config` for an install it holds treats the install as revoked or broken and asks the
household to configure it again; retrying the same URL does not help.

### 5.1 Manifests and the configure page

| Route | Answer |
|---|---|
| `GET <base>/manifest.json` | The unconfigured manifest (every member's resources, `behaviorHints.configurationRequired: true`), `Cache-Control: public, max-age=3600, stale-while-revalidate=600`. |
| `GET <base>/<segment>/manifest.json` | The install's manifest: only its members' resources, `configurationRequired: false`, and `denInstallId` when the config has an `iid`. `Cache-Control: private, max-age=3600, stale-while-revalidate=600`. |
| `GET <base>/<segment>/configure` | The configure page itself, served only for an admitted segment (the same refusals as the manifest), so a stock client's Configure button reaches it. The page never receives the opened config. |
| `GET <base>`, `<base>/`, `<base>/configure` | The configure page. |

These routes take `GET`, `HEAD` and `OPTIONS`; any other method is `405 {"error": "method_not_allowed"}` with
`Allow: GET, HEAD, OPTIONS`. They answer cross-origin (CORS), so a browser-based Stremio client can read them.

### 5.2 Scope

A Scout member with `"scope": "availability"` is the read-only form a browser holds. It answers the manifest and the
availability batch (`POST <base>/<segment>/availability`). Every route that lists, plays or cancels streams, and the
account line, answers `403 out_of_scope` for it, unless the request carries Remux's service key in
`X-Den-Remux-Key` (compared in constant time; never accepted while the server has no Remux key). A scope is honoured
only in a sealed config: a plaintext config with a `scope` is refused (`400 bad_config`).

## 6. Play tickets

With sealing on, a stream list names each release's play URL as a ticket:

```text
<base>/p/<ticket>
```

A ticket stands in for the config segment and the release in one opaque string, minted for one release of one
install. **Clients treat it as opaque**: they never build, parse or modify one, and never derive anything from its
length or bytes.

For a second server implementation, the form is:

```text
ticket  = base64url( nonce (24) ‖ XChaCha20-Poly1305(K_play, nonce, aad = "", payload) ‖ tag (16) )
K_play  = HKDF-SHA256(salt = none, ikm = a sealing private key, info, 32 bytes)
info    = "den-hearth/den-addon/play/v1"   (Den addon)   |   "den-scout/play/v1"   (standalone Scout)
payload = JSON: h (info-hash) or u (direct link), f, s, e, d ([service, token] per account), x (expiry, unix
          seconds), i (install id), p (epoch), scope, z (release size in bytes), rt, tt, sd (seeders the
          indexer listed, absent when it listed none)
```

One `K_play` is derived per keyring key; tickets are minted with the current key and opened with any. A ticket
authenticates or it is refused; the payload is never readable to its holder.

| Route | Answer |
|---|---|
| `GET <base>/p/<ticket>` | Resolves the release through the install's account: a redirect (`302`) to the media, or the same answers the stream route's play gives. |
| `DELETE <base>/p/<ticket>` | Cancels the add the ticket names, on stores that support it. `?op=reannounce` reannounces it instead. |

A viewer's play does not wait on a download that cannot finish. `GET <base>/p/<ticket>` answers the release's `dead`
answer, `404 {"error": "dead_link"}`, so the client moves to the next source, as soon as the debrid reports the
fetch:

- `failed`; or `stalled` with an empty swarm (seeds and peers known and 0); or
- at 0% with no rate and seeds known and 0, when the ticket's `sd` is 0, or at least 15 seconds after Scout first
  answered that release's play with a `202`.

A healthy torrent that reports 0 seeds for its first moments keeps the `202` until then. The debrid's download is
left running, and `?probe=1`, `?prefetch=1` and a service's own read keep the `202`, so a library download's stall
clock (library-v4 `download_status`) is unchanged.

Refusals, `Cache-Control: no-store`:

| Answer | When |
|---|---|
| `410 {"error": "ticket_expired"}` | The ticket authenticated and its expiry has passed. The client fetches the stream list again for a fresh ticket. |
| `400 {"error": "bad_ticket"}` | The ticket is over 16,384 characters, does not decode, does not authenticate under any key, carries a malformed payload, or names an install refused by §5 (revoked, epoch too old). |
| `404 {"error": "not_found"}` | Sealing is off: `/p/` is not a route then. |
| `503 {"error": "config_key_invalid"}` | As §5. |

- **Lifetime**: the server's ticket TTL from when the list was built; **24 hours** by default. A client may use a
  ticket from a list it holds until then, including across a viewing session; past it, the answer is `410`.
- A ticket cannot be revoked by itself. Revoking its install, raising the epoch past it, or removing its sealing key
  from the ring refuses it.
- A warm stream-list cache hit is served without opening the config, so for a short while after a revocation an
  install can still read a list it had cached. Every play URL in that list is refused.

### 6.1 Without sealing: the legacy play route

With sealing off a list's play URLs repeat the config segment: `<base>/<segment>/play/<token>`, where `token` is
`base64url({"h": <info-hash>, "f": <file index>, "s": <season>, "e": <episode>})` with the optional members omitted.
A list with sealing off hands out a direct link as it is. With sealing on the legacy route stays open only until the
operator's cut-off time and then answers `403 {"error": "legacy_play_closed"}`. A malformed token is
`400 {"error": "bad_token"}`; a refused segment is `400 bad_config`.

## 7. What a leaked URL or ticket grants

| Leaked | Grants | Does not grant | Ends when |
|---|---|---|---|
| A **sealed config URL** (`<base>/<segment>/…`) | Acting as the install: listing streams, resolving and playing releases and checking availability through its debrid account (spending its add allowance), reading its account line, cancelling or reannouncing adds, using its subtitle and trailer members with their provider keys, and seeing its install id. A Scout member scoped `availability` grants, of Scout, only the manifest and the availability batch. | The debrid token or provider keys themselves (only the server's private key opens the segment); changing the config; any other install. | The install is revoked by id, its epoch falls below the server's minimum, or every key that opens it leaves the ring. |
| A **play ticket** | Resolving that one release through that install's account, being redirected to its media, and cancelling or reannouncing that add. | Listing, any other release, or the account's token. | It expires (24 hours by default) or its install is refused (§5). |
| A **plaintext config URL** (sealing off) | The debrid token and every provider key, in clear text. | — | The account tokens themselves are rotated. |

Every URL in this file is a bearer credential. A client:

- MUST NOT log, display or send a config URL or ticket to a third party; when it shows an install, it shows the
  install id (`denInstallId`), never the segment.
- MUST treat `410 ticket_expired` as "fetch the stream list again", not as a failed release.
- MUST NOT retry `400 bad_config` or `400 bad_ticket` for the same URL.
