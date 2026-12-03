# Addon activity events, v1

The provider-neutral contract from a Den action to an enabled addon's activity resource. Hearth adapts these
records to Stremio `player` and `library` requests, but clients record what happened rather than constructing a
provider request. Producer implementations are outside this contract.

[`../vectors/activity-events-v1.json`](../vectors/activity-events-v1.json) is normative for mapping, consent,
deduplication, retry and cutover.

## 1. Consent and capability

Activity sharing is off by default. A setting is keyed by the exact persistent `profileId` and
`addon:<authority>` and contains independent `player` and `library` scopes. Each scope has an `enabled` boolean,
its own monotone `generation`, and its own `enabledAt` fence. `player` covers play/progress; `library` covers
watched, unwatched, save and remove. The setting may be offered only when the current manifest declares the
matching `player` or `library` resource. Owner enables their own setting; Owner also manages a Kid's setting.
Visitor/guest has no setting and never produces activity.

Changing a scope advances only that scope's generation; enabling it also starts its new `enabledAt` fence. It does
not change the other scope's generation or fence, so toggling player consent cannot invalidate queued library
activity and vice versa. Nothing before a scope's fence is backfilled. Capture makes one target record per addon
whose matching scope is currently enabled, stamped with that scope's generation. Delivery derives the scope from
`kind` and rechecks the same profile, addon, scope boolean and scope generation; disabling immediately makes that
scope's pending records ineligible, and re-enabling cannot revive them. Installing, declaring or configuring an
addon is not consent.

## 2. Neutral event

An event has exactly one target and this shape (kind-specific members follow):

```json
{"v":1,"eventId":"01JZ...","profileId":"owner","addon":"addon:11111111111111111111111111111111","kind":"progress","occurredAt":1790000000000,"content":{"namespace":"addon:11111111111111111111111111111111","type":"series","id":"stock:shared"},"video":{"content":{"namespace":"addon:11111111111111111111111111111111","type":"series","id":"stock:shared"},"id":"stock:shared:s1e2"},"locator":{"type":"series","contentId":"stock:shared","videoId":"stock:shared:s1e2"},"state":"paused","positionMillis":420000,"durationMillis":2400000,"consentGeneration":3}
```

`eventId` is an opaque, globally unique producer event id. `occurredAt`, `positionMillis` and `durationMillis` are
non-negative safe-integer milliseconds; unknown duration is zero. Content and video are the unmodified
content-identity-v1 identities, and `video.content` MUST equal `content`. `locator` contains the target addon's
original type, Meta ID and Video ID; values are opaque and are URL-encoded, never parsed, normalized, remapped or
replaced with a guessed TMDB/IMDb id. A locator may come from the exact addon projection used for the action or an
unambiguous supported external identity. Without one, capture settles `skipped:unsupported_identity`.
`consentGeneration` is the generation of the event kind's player or library scope, never a generation shared by
both scopes.

Kinds are:

| Kind | Required extra members | Scope |
|---|---|---|
| `play` | `video`, locator Video ID, position/duration | player |
| `progress` | the same plus `state: playing \| paused \| stopped` | player |
| `watched`, `unwatched` | optional `video`; locator Video ID is present iff video is | library |
| `save`, `remove` | no video | library |

Explicit Den completion creates a stopped progress event and a watched event carrying the completed `video`.
Neither Hearth nor the adapter infers watched state from a percentage. Presence of the event's complete `video`
identity is the only granularity switch for watched/unwatched: a video-specific action includes it and the locator
Video ID, while a content-wide action omits both. A multi-video user action is split into one stable ordered event
per video, so every upstream request remains below the 100-video bound.

## 3. Single producer and deduplication

The device that owns the playback session records its play/progress/completion events. The client that originates
a library mutation records its save/remove/watched/unwatched event. Applying a synced mutation, receipt or event on
another device never records it again. A playback owner assigns `eventId` from its session id and monotone event
sequence; a library origin assigns it from the durable mutation id and action. Ownership transfer ends the old
producer before the successor starts a new sequence.

Hearth accepts repeated uploads idempotently on `(profileId, addon, eventId)`. This suppresses producer-upload and
cross-device replay duplicates before provider delivery. It does not make the upstream request exactly once.

## 4. Adapter mapping

The current manifest must declare the resource and match its `types` and `idPrefixes` against the exact locator
ID (`videoId` for player, `contentId` for library). Otherwise the target settles without sending. The Stremio
adapter maps the neutral event as follows; every extra value shown as decimal text is sent in protocol
milliseconds:

| Den kind | Resource / id | Extra arguments |
|---|---|---|
| play | `player` / Video ID | `action=start`, `currentTime`, `duration` |
| progress | `player` / Video ID | `action=start|pause|stop` from playing/paused/stopped, plus the same times |
| watched/unwatched | `library` / Meta ID | matching action and optional `videoId` |
| save/remove | `library` / Meta ID | `action=libraryAdd|libraryRemove` |

The route is the standard `/{resource}/{type}/{id}/{extraArgs}.json`; the response body is ignored. Stable Den
identity, profile, event id and consent generation are not added to the Stremio request. The authority resolves to
the installation's current endpoint and configuration without changing identity.

## 5. Offline queue and delivery truth

Each `(profileId, addon)` queue is FIFO with one request in flight. A later event waits until the head succeeds or
settles, so save/remove and watched/unwatched cannot invert. The queue holds at most 256 events, and an event expires
24 hours after `occurredAt`; on overflow the oldest record settles `dropped:buffer_full`. Offline detection does not
consume an attempt. HTTP attempts occur at most six times, no later than expiry, with the vectors' minimum delays
after each preceding attempt (the first delay is zero).
2xx succeeds; 408, 429, 5xx, timeout and connection loss retry; other HTTP status and lost eligibility settle
without retry. Settling a head advances the queue.

Delivery is **best effort, not exactly once**: the observable provider count is zero, one or more. A timeout can
occur after the addon accepted the request, so retry may deliver the same activity twice. The Stremio request has
no event id or acknowledgement contract with which the addon could prove deduplication. Exhaustion, expiry,
overflow or a terminal response may lose external delivery; Den's own progress/library state remains authoritative.

## 6. Profile, policy and cutover boundaries

Capture is pinned to the authenticated profile at the action. Switching profile ends that playback ownership;
delivery never substitutes the newly selected profile or another profile's setting/configuration. Kid content
policy and approval are checked before the action and again before enqueue; disallowed activity is not exported.
Visitor/guest and deleted profiles have no queue. An addon sees only the enabled protocol request, never Den profile
identifiers, although enabling the same addon account for two profiles intentionally sends both profiles' actions
to that account.

V1 requires library wire 6 and `x-den-addon-activity: 1`. The minimum product builds are in the vectors. Activation
force-updates older clients before exposing settings or accepting events; unsupported contract/build/wire receives
HTTP 426 `update_required`. There is no legacy bridge, implicit enablement, backfill or dual delivery. Existing
installations begin disabled.
