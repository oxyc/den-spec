# Playback sessions, v1

The neutral contract between Den clients and the service that prepares and delivers media. A client can choose a
source option, wait, play, renew an expiring URL, change tracks or replace a failed source without knowing a
provider, account, torrent, scheduler or transport error. Upstream detail is display text only.

[`../vectors/playback-sessions-v1.json`](../vectors/playback-sessions-v1.json) pins the state transitions and
cutover decisions. Words: *MUST* is a compatibility rule; *should* is advice.

## 1. Capability and cutover

Every request sends these headers, including the capability request:

| Header | Value |
|---|---|
| `x-den-playback-sessions` | `1` |
| `x-den-client` | `apple-tv`, `apple-mobile` or `web` |
| `x-den-client-version` | the product's positive safe-integer build/revision |
| `x-den-interface-locale` | a well-formed BCP 47 interface locale |

`GET /playback/capabilities` is `Cache-Control: no-store` and answers:

```json
{"minimumClientVersion":1533,"playbackSessions":1,"v":1}
```

The minimum is selected for `x-den-client`; version numbers are comparable only within that product. The service
checks the client and contract versions before authorizing or changing anything. An incompatible request is HTTP
`426` with:

```json
{"action":"update_required","displayText":"Update Den to play this title.","error":"minimum_client_version","minimumClientVersion":1533,"playbackSessions":1,"v":1}
```

For `web`, `action` is `reload`; the page stops playback work, discards its loaded application state and reloads
the current deployment. A stale page which gets the same refusal again shows its localized `displayText` instead
of looping. Native clients use `update_required`, show that text and make no playback request. `displayText` is in
the requested locale and is never parsed. There is no old/new translation: a coordinated deployment raises the
minimum only after the v1 service and supported clients are available.

An implementation can advertise other contracts beside this object. Absence of `playbackSessions`, a value other
than `1`, an unknown `action`, or an invalid minimum is unsupported, never permission to try a legacy operation.

## 2. Identities

Playback-owned v1 ids are opaque ASCII strings of 1–128 characters. The shared `sourceOptionId` instead keeps
the exact format and lifetime defined by source presentation v1 (#116). Prefixes in examples are explanatory, not
syntax. Clients compare an id only with another id from the same field.

| Value | Lifetime and meaning |
|---|---|
| `sourceOptionId` | The exact value from the selected stream's `denSource`: an opaque, non-empty identifier scoped to the source authority. It stays stable across list refreshes while the same option exists, MUST NOT be derived from an expiring media URL, and expires when that option does. It is never a content/video id, continuity id, playback-session id, preparation-job id or media URL. |
| `preparationHandle` | The caller's handle for one durable preparation. It remains usable across retries and a session which adopts it. Possession does not bypass authorization. |
| `jobId` | The durable worker job behind that preparation. It is status identity, not a handle or credential. |
| `sessionId` | One controllable playback session. It is stable through renewals, retries, replacement and track changes. |
| `continuityId` | A caller-supplied or service-issued binge grouping. The next episode may have a new session and receipt while retaining this value. |
| `receiptId` | The terminal playback receipt identity attached when the session starts. It is stable for that session. |
| `requestId` | A fresh idempotency key for one mutating operation (§3). It is none of the identities above. |
| media/sidecar URL | An expiring bearer for bytes. It is replaceable delivery data and MUST NOT be stored or compared as identity. |

Using a value in a field of another identity kind is invalid even when its bytes happen to match. Content/video
identity is a separate contract and is carried here only as opaque `contentRef`.

## 3. Common rules

JSON members shown as required are required; unknown members are ignored. Integers are exact JSON integers in
`[0, 2^53 - 1]`. Times are Unix ms. An interface locale is required on every operation that can produce
`displayText`. Fixtures record the common header as `interfaceLocale` beside the request.

Every mutating request has a `requestId`. Under one authenticated principal and operation kind, an exact replay
returns the same identity and current representation without repeating the effect. Reusing it with different
input is `409 {"error":"idempotency_conflict","v":1}`. Dedupe records live at least as long as the preparation
or session they created or changed. In particular, replaying start or retry cannot create another session, job or
retry attempt.

Authorization comes from the authenticated request context, never from client-supplied role or network location.
The neutral grants are:

`prepare`, `start`, `retry`, `renew`, `replace`, `select_tracks`, `close`, `deliver_lan`, `deliver_remote`.

An operation requires its named grant; start/replacement also require the requested delivery grant. A guest,
receiver or household member has exactly the grants issued to it. Role, being on the LAN, knowing an id, and an
`allowedActions` value grant nothing. Refusal is `403 {"error":"not_allowed","v":1}` with no effect.

Every representation includes `allowedActions`, the sorted intersection of the principal's grants and actions
valid in the current state. Clients use it to enable controls, but the service authorizes every request again.

## 4. Selection, preparation and start

A selection is exactly one of:

```json
{"mode":"automatic"}
{"mode":"explicit","sourceOptionId":"src_H7sm9wQ2"}
```

Automatic selection delegates choice to the service. Explicit selection carries the exact `sourceOptionId` from
the selected stream's `denSource` object in source presentation v1 (#116); there is no playback-local alias or
derived id. Clients do not rank or decode it. A stale/unknown id fails neutrally (§6).

`POST /playback/preparations` requires `prepare` and accepts:

```json
{"contentRef":"video-opaque","requestId":"request-prepare-a","selection":{"mode":"explicit","sourceOptionId":"src_H7sm9wQ2"},"v":1}
```

It creates one durable preparation and returns its `preparationHandle`, `jobId` and §5 representation. `POST
/playback/preparations/{preparationHandle}/retry` requires `retry` and a new `requestId`. A retry advances the
existing job's attempt; it does not create a preparation or job. Replaying that retry does not advance it again.
`POST /playback/preparations/{preparationHandle}/close` requires `close` and `requestId`, releases the durable
preparation owner and returns `{"closed":true,"preparationHandle":"prep-a","v":1}`. Exact replay has the same
answer. If a session also owns the job, that session and its delivery remain usable; later preparation controls
return `410 {"error":"preparation_closed","v":1}`.

`POST /playback/sessions` requires `start`, a delivery grant, and accepts:

```json
{"contentRef":"video-opaque","continuityId":"binge-7","delivery":"lan","requestId":"request-start-a","selection":{"mode":"automatic"},"v":1}
```

It may instead carry `preparationHandle`; then `contentRef` and `selection` are omitted and come from that
preparation. The answer has a new stable `sessionId` and `receiptId`, plus the adopted handle and job.

### Receiver intent

Start and replace bodies may carry an optional `player` member:

```json
{"contentRef":"video-opaque","delivery":"lan","player":"airplay","requestId":"request-start-b","selection":{"mode":"automatic"},"v":1}
```

`airplay` or `cast` means a remote receiver (an AirPlay or Cast device), not the device that sent the request, will
fetch and decode this session's delivery. The service MUST then prepare only a delivery that kind of receiver can
play as delivered, or answer a neutral failure (§6); an automatic selection prefers a source the receiver can play,
and an explicit selection the receiver cannot play as delivered is prepared another way or fails neutrally, never
silently swapped for another source. `player` changes no identity, authorization, delivery kind or track intent, and
is never echoed as a control field. Any other value is ignored exactly like an unknown member: the request behaves as
if `player` were absent.

`player` is session intent:

- start sets it; a start without it (or with an ignored value) has none;
- renew, session retry and track changes keep it and prepare under it;
- a replace that names it sets it for the session, and a replace that omits it keeps the session's current intent;
- a replacement that fails leaves the intent unchanged, as it leaves the rest of the session (§5);
- nothing clears it within a session. A new session, such as the next episode, starts without it unless its own
  start names it.

A start that adopts a `preparationHandle` may carry `player`. The adopted preparation's existing delivery is not
prepared again; the intent applies from the session's next renew, retry, replace or track change. A client that needs
it from the first delivery starts immediately with `contentRef` and `selection`. As part of the request body, `player`
takes part in idempotency (§3): replaying a start or replace with a different `player` is an idempotency conflict.

An immediate start is not a second scheduler: it atomically creates the same durable preparation/job records the
preparation endpoint would, adds session ownership, and returns their handle and id. Starting from an existing
handle adds session ownership to that exact job. A durable preparation retains its original owner until separately
closed; closing its session releases only the session owner. An immediate preparation has only session ownership,
so session close may cancel/release its job. Implementations deduplicate equivalent work internally only if these
identities, ownership and idempotency rules remain true. `start` and `replace` authorize their own internal
preparation; they do not additionally require the caller to hold `prepare`.

When `jobId` names a Hearth-jobs-v1 job, `preparation:<preparationHandle>` and `session:<sessionId>` are durable
owners in that contract's last-owner decision. Creating/adopting a preparation and registering its owner are one
transaction; starting from it adds the session owner before the preparation owner can be released. A Hearth request
or season cancellation therefore cannot stop the job or its shared provider work while either playback owner
remains. Conversely, playback close does not stop work still owned by an active Hearth request/reference. This
ownership link carries no Hearth command authority: playback retry/close remains authorized by this contract.

## 5. Representation and delivery

A preparation or session representation contains:

```json
{
  "allowedActions":["close","renew","select_tracks"],
  "availability":"ready",
  "continuityId":"binge-7",
  "delivery":{"expiresAt":1796200300000,"kind":"lan","url":"https://media.invalid/m/one"},
  "jobId":"job-a",
  "preparationHandle":"prep-a",
  "progress":{"percent":100},
  "receiptId":"receipt-a",
  "sessionId":"session-a",
  "tracks":{},
  "v":1
}
```

Preparation representations omit session-only members. `availability` is `preparing`, `ready`, `unavailable`,
`failed` or `closed`. `progress`, when present, contains integer `percent` in `0...100` and optional localized
`displayText`; it is absent when unknown. A client never derives readiness or timing from the text or percentage.

`delivery` exists only when ready. `kind` is `lan` or `remote` and matches the authorized request. `url` is HTTPS,
expires at `expiresAt`, and may change at any time the representation is refreshed. A client logs neither media nor
sidecar URLs. Fetch/transport details and upstream codes never appear as structured control fields.

`POST /playback/sessions/{sessionId}/renew` requires `renew`. It returns fresh unexpired media and sidecar URLs
without changing the session, preparation, job, continuity, receipt, requested tracks or logical track handles.
Renewal is safe before expiry; an expired URL does not imply an expired session.

`POST /playback/sessions/{sessionId}/replace` requires `replace`, a delivery grant, `requestId` and a selection.
It may create a new preparation handle/job for the new source, but keeps `sessionId`, `continuityId`, `receiptId`
and requested track intent. The prior preparation owner is released only after the replacement is committed. A
failed replacement leaves the old session representation intact.

`POST /playback/sessions/{sessionId}/retry` requires `retry` and accepts
`{"requestId":"request-session-retry-a","v":1}`. It is valid only for an active failed session whose
representation currently includes `retry` in `allowedActions`. It advances the attempt of that session's current
preparation/job and returns the current session representation; it creates no session, preparation, job or
receipt. The `sessionId`, `preparationHandle`, `jobId`, `continuityId`, `receiptId` and requested track intent are
preserved. Exact replay returns the same current representation without advancing another attempt. This operation
is distinct from preparation retry: the preparation endpoint controls a standalone durable preparation, while the
session endpoint controls the failed session that owns the same kind of preparation/job record.

`POST /playback/sessions/{sessionId}/close` requires `close` and `requestId`. It revokes delivery URLs, releases
session ownership and returns `{"closed":true,"sessionId":"session-a","v":1}`. Exact replay has the same answer;
later control requests return `410 {"error":"session_closed","v":1}`. Closing never writes a playback receipt or
changes its identity; terminal evidence does that through the receipt contract. Releasing a playback owner cancels
the preparation job only when it was the last request/reference/preparation/session owner, and releases provider
work only when that job was also its last work reference (Hearth-jobs-v1 §2).

## 6. Neutral failure

A non-ready representation may contain:

```json
{"code":"temporarily_unavailable","displayText":"This source is still warming up.","retryAt":1796200015000,"scope":"source"}
```

`code` is one of `not_found`, `not_allowed`, `temporarily_unavailable`, `expired`, `service_unavailable` or
`failed`. `scope` is `source` (another source may work), `session` (act on this session) or `service` (source changes
cannot help). `retryAt` is present only when retrying the represented preparation or session can help and is the
earliest server time at which the client may offer/send that representation's retry operation. Before that time
`retry` is absent from `allowedActions`; a retry request returns `409
{"error":"retry_too_early","retryAt":1796200015000,"v":1}` without advancing the attempt. `allowedActions`
still decides whether the caller may retry or replace. A source-scoped failure may offer retry and replacement; a
session-scoped failure may offer session retry but not replacement; a service-scoped failure may offer retry but
never replacement. Preparation representations never offer session-only replacement.

Clients branch only on `code`, `scope`, `retryAt`, `availability` and `allowedActions`. `displayText` is localized
plain text, may include upstream descriptions such as provider names or seeder counts, and is never parsed,
matched, ranked or sent back as control data. An unknown code is treated as `failed`; an unknown scope disables
automatic retry/replacement.

## 7. Tracks

Tracks are session-scoped logical choices with opaque handles:

```json
{
  "audio":[{"handle":"audio-en","label":"English","language":"en"}],
  "selection":{"audio":{"active":"audio-en","fallback":false,"requested":"audio-en"},"subtitle":{"active":null,"fallback":false,"requested":"off"}},
  "subtitles":[{"delivery":{"kind":"sidecar","format":"vtt","expiresAt":1796200300000,"url":"https://media.invalid/s/es"},"handle":"sub-es","label":"Español","language":"es"}]
}
```

`language` is BCP 47 or `und`; `label` is localized display text. Subtitle delivery is either
`{"kind":"embedded"}` or the shown HTTPS sidecar with `format` and expiry. URLs are delivery, not handles.

`PUT /playback/sessions/{sessionId}/tracks` requires `select_tracks`, `requestId`, and any changed requested value:

```json
{"audio":"audio-en","requestId":"request-tracks-a","subtitle":"sub-es","v":1}
```

Audio is a listed handle or `automatic`; subtitle is a listed handle, `automatic` or `off`. `requested` records
that durable intent. `active` is the handle actually delivered or null. For an explicitly requested handle,
`fallback` is true exactly when that handle is unavailable and `active` differs; `automatic` and `off` are never
fallback by themselves.
An implementation chooses fallback by its own neutral language/accessibility policy, never provider detail.

Renewal preserves requested/active handles and only refreshes URLs. Replacement maps the same logical track to the
same handle when available. Otherwise it preserves `requested`, exposes the fallback `active`, and sets `fallback`
true; if a later delivery restores the requested track it becomes active again. Thus a delivery change never
silently changes the user's track intent.

## 8. Continuity and receipts

Renew, retry, replacement, track change and URL refresh retain `sessionId`, `continuityId` and `receiptId`. A replay
of start returns those same values. A genuinely new episode has a new start `requestId`, session and receipt, but
may carry the prior `continuityId`; this is the only identity shared by the binge. Receipt evidence names the
session's fixed receipt and content, not its replaceable source, job, URL or track URL.

## 9. Fixture requirements

Clients and services replay the vectors. They cover explicit and automatic selection, immediate and durable
preparation ownership, start/retry idempotency, source- and service-scoped failures, retry timing, renewal,
replacement, close, stable track intent, receiver intent, sidecars, authorization, locale, continuity/receipt identity
and the native/Web minimum-version decisions. A consumer passes only when its decisions equal every `expected` object;
display text may vary only in cases which explicitly provide localized alternatives.
