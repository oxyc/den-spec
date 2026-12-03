# Hearth jobs v1

This contract moves download execution out of Den clients and into Hearth. Hearth is the only scheduler after the
cutover: clients state durable user intent, read neutral projections and invoke the actions Hearth advertises. A
client never chooses a provider release, polls provider work, races alternatives, reannounces, or holds a download
lease. Closing every client therefore does not stop a job.

This is a coordinated replacement of library-v4 §17's download queue, not a second queue. That section remains the
format of the conversion input. Once the Hearth-owned marker below reaches `freezing`, its schedulers and mutation
operations are retired permanently for that household.

## 1. Advertisement and client gate

Every job read or command carries a client kind (`web` or `native`) and a non-negative safe-integer client
generation. A successful response advertises:

```json
{"denJobs":{"version":1,"targetResolution":1,"minimumClientGeneration":1,"cutoverId":"cut_7Qm2","phase":"active"}}
```

The identifiers in this contract are non-empty opaque strings. Callers compare an identifier only for equality and
MUST NOT parse, derive or substitute it. In particular, target, job, command, request, reference, work and cutover ids are
not content ids, source-option ids, release identities, playback-session ids, continuity ids or media URLs.

`targetResolution: 1` is the additive capability for the descriptor and route in §2. Its advertisement neither
changes the cutover phase nor grants scheduler authority. The existing client-generation gate applies to target
resolution before its route is handled, and `freezing` returns the same HTTP 503 `jobs_cutover_in_progress` before
lookup or registration. The operation itself never starts preparation.

The gate runs before route handling, idempotency lookup or any side effect:

- an incompatible native client receives HTTP 426 with
  `{"error":"client_update_required","minimumClientGeneration":1}` and shows Update Required;
- a stale hosted Web client receives HTTP 426 with
  `{"error":"client_reload_required","minimumClientGeneration":1,"reload":true}`. It reloads once without
  replaying the mutation. If the newly served build is still incompatible, it shows Update Required;
- during `freezing`, every old or new job mutation receives HTTP 503 `jobs_cutover_in_progress`; reads may expose
  the phase but no action; and
- after `active`, every legacy queue mutation returns HTTP 410 `legacy_jobs_retired`. This includes library-v4
  `download_*` operations, writes or merges of `set:download:*` and `set:download-lease`, legacy provider-control
  operations, and replacement of `/wanted`. A current client does not make these calls; being current does not make
  an old `/wanted` replacement legal.

Edge applies the same generation and phase gate to all authenticated mutation routes for the household. An older
native client consequently cannot bypass the job route by writing an ordinary legacy queue record. Hearth gates the
provider-control routes. Reads needed to explain Update Required may remain available.

## 2. Durable records and projections

Hearth durably stores commands, requests, request references, jobs, work references and the cutover marker before
answering a mutation. Timestamps are integer Unix milliseconds. The examples use readable ids only as fixed test
values; their spelling carries no meaning.

### Request and request-reference records

A **request** is the user's durable intent and history:

```json
{
  "requestId":"req_M8v1",
  "kind":"season",
  "target":{"kind":"season","ref":"content_S2"},
  "status":"active",
  "requestedAt":1796200000000
}
```

`kind` and `target.kind` are `film`, `episode` or `season`; `target.ref` is a content reference from the content
contract and remains opaque here. Request status is `active`, `completed` or `cancelled`. A season is durable user
intent over episodes, not an opaque season execution job: it stays one request and gains one request reference and
one episode job for each episode. An unaired or unresolved episode may have a `wanted` job while a sibling is active
or completed. Discovery of another episode atomically appends its reference/job to that same request; it does not
replace the request, reuse a sibling reference, or discard prior history. Provider work may still be shared by
those episode jobs under *Work references* below.

Only a request originally accepted with `kind: season` has that expansion behavior. An episode request never gains
sibling episodes, even when another request names the same series and season. The append is a Hearth-owned durable
event: it allocates one new reference/job, stores both before scheduling, and replay of the same discovered episode
returns the existing pair.

A **request reference** is the durable join from intent to execution:

```json
{"referenceId":"ref_J4c9","requestId":"req_M8v1","jobId":"job_A2p5","status":"active"}
```

Its status is `active`, `completed` or `cancelled`. Several requests may reference one job, and one season request
may reference several jobs. Cancelling changes only the selected request or reference. Completed references remain
completed history when the rest of a season is cancelled.

### Job records

A job is Hearth's durable, provider-neutral execution record:

```json
{
  "jobId":"job_A2p5",
  "target":{"kind":"episode","ref":"content_E2"},
  "state":"active",
  "attempt":1,
  "progress":{"completedBytes":524288000,"totalBytes":2147483648},
  "actions":["cancel"],
  "createdAt":1796200000000,
  "updatedAt":1796200300000
}
```

`attempt` starts at one and advances only for an accepted retry. Progress is optional and contains non-negative
safe integers. `totalBytes`, when present, is positive and no smaller than `completedBytes`. It is a coarse display
snapshot, not a command clock; rates, ETA, seeds, peers, cache status and provider polling answers are absent.

The neutral states and exact v1 actions are:

| State | Meaning | `actions` |
| --- | --- | --- |
| `queued` | accepted and waiting for Hearth to execute | `cancel` |
| `wanted` | requested, but no executable source is known yet | `cancel` |
| `active` | Hearth is executing or reconciling the job | `cancel` |
| `failed` | execution stopped and the same job may be tried again | `retry`, `cancel` |
| `completed` | preparation completed; durable history remains | none |
| `cancelled` | no active request reference needs this job | none |

Actions are grants, not suggestions inferred from state or progress. They appear once, in the table's order. A
client sends only an advertised action and refreshes after any conflict. Playback readiness and expiring playback
capabilities are obtained through the source/playback contracts; a completed job does not turn its id or an old URL
into a playback capability.

### Target descriptors and resolution

A **target descriptor** is the one durable, Hearth-owned companion for an opaque target. It carries the target,
content-identity-v1 content identity, the applicable video identity for a film or episode or group identity for a
season, and only available display-safe facts:

```json
{
  "target":{"kind":"episode","ref":"target_harbor_s1e2"},
  "content":{"namespace":"addon:11111111111111111111111111111111","type":"series","id":"harbor"},
  "video":{"content":{"namespace":"addon:11111111111111111111111111111111","type":"series","id":"harbor"},"id":"harbor:s1e2"},
  "name":"Harbor Lights",
  "videoTitle":"Still Water",
  "season":1,
  "episode":2,
  "artwork":{"poster":"https://images.invalid/harbor.jpg"},
  "displayLocale":"en-US"
}
```

`name` and `displayLocale` are always present. `videoTitle`, `season`, `episode` and `artwork` are present only when
known; artwork retains neutral display roles such as poster, background, logo, banner and shape. A season replaces
`video` with its complete `group` identity. The nested identities reproduce `content`, and descriptor `target.kind`
selects the applicable identity. Descriptors contain no provider or release identity, cache result, ticket,
temporary URL, polling state, candidates or ranking. They are not source or playback capabilities.

An authenticated client resolves a target with `POST /den/<config>/jobs/targets/resolve`. The body is exactly one
of these provider-neutral shapes:

```json
{"kind":"episode","content":{"namespace":"tmdb","type":"tv","id":"1399"},"video":{"content":{"namespace":"tmdb","type":"tv","id":"1399"},"id":"episode:2:1"}}
{"kind":"season","content":{"namespace":"tmdb","type":"tv","id":"1399"},"group":{"content":{"namespace":"tmdb","type":"tv","id":"1399"},"id":"season:2"}}
```

`film` also uses `video`. These content-identity shapes preserve arbitrary addon types and ids, so they remain a
practical superset of Stremio identities. The body cannot contain a client-created target, episode list, release
selection, presentation field or provider locator. Hearth applies the authenticated profile's ordinary content
policy and selected interface locale from authenticated request context. It returns
`{"target":<opaque target>,"descriptor":<target descriptor>}` only after durably registering both. The durable
key is the authenticated configuration authority plus `kind` and the exact neutral content/video-or-group
identity. Repeating it returns the same target. A different locale may change only display fields and
`displayLocale`; it cannot change the target or identities.

Before returning a season, Hearth obtains and durably registers the authoritative ordered video catalog for that
exact group. Registration includes unavailable and unaired videos and does not require any playable source. A
later season `start` uses that registered catalog, so the client neither supplies an episode list nor derives one
from currently playable streams.

### Work references and owners

Hearth may let several jobs share provider work, such as episodes in one season release. It records each membership
as a private durable **work reference** containing opaque `workId`, `workReferenceId` and `jobId`. None is a provider
release identity and none is returned in the client job projection.

A private work record contains its opaque `workId` and neutral `queued`, `active` or `cancelled` state. The private
work-reference graph is the only post-cutover join from jobs to provider execution. Provider identity and tickets
remain server execution data and are absent from requests, jobs, client reads and migration receipts.

An active request reference is one job owner. Playback-sessions-v1 adds durable preparation and live session owners
to the same job; those are not a second kind of job or scheduler. Playback registers an owner in the same durable
transaction that creates/adopts the preparation, and releases it only when the corresponding preparation/session
close or replacement commits. Authorization expiry prevents new control but does not silently erase an existing
live session owner; playback closes or expires it by its own contract.

Cancelling a request reference cancels a job only when that job has no other active request reference **and** no
playback owner. Closing playback cancels a non-completed job only after the last request/preparation/session owner is
gone. Cancelling a job releases its work reference. Hearth may cancel the underlying provider work only when no
active work reference remains; a work reference remains active while its job has any owner. Thus cancelling one
episode never cancels shared work still needed by a sibling or an authorized preparation, and cancelling a season
request cannot stop work serving a live playback session. Completion releases or completes the references by the
same rule. Owner changes, job cancellation and work-reference release are one durable transaction.

## 3. Commands and idempotency

All mutations use one envelope:

```json
{
  "commandId":"cmd_N6r3",
  "cutoverId":"cut_7Qm2",
  "type":"start",
  "arguments":{"kind":"episode","target":{"kind":"episode","ref":"content_E2"}}
}
```

The caller creates `commandId`; Hearth creates every other new id. Hearth atomically stores the canonical command
payload, its result and all record changes before returning. Repeating the same id with the same canonical payload
returns the stored result, including the same request, reference and job ids, without executing again. Reusing it
with a different payload returns HTTP 409 `command_id_conflict`. A command naming another or retired `cutoverId`
returns HTTP 409 `cutover_changed` without a side effect.

- **`start`** takes `kind` and `target`. The target must already have its Hearth-owned descriptor. For a film or
  episode it creates a request, request reference and `queued` job. For a season it creates one season request and,
  in the same command transaction, a distinct reference/job for every video in the authoritative registered
  catalog; executable episodes are `queued` and unavailable or unaired episodes are `wanted`. The result
  contains every created reference/job id in episode order. Exact command replay returns those arrays unchanged and
  cannot allocate another episode job. Hearth may attach another request for the same episode target to an existing
  non-cancelled job, but this does not merge request histories.
- **`retry`** takes `jobId` and an active `referenceId`. It is accepted only when the job advertises `retry`. It
  keeps `jobId`, advances `attempt`, clears progress, moves to `queued` and preserves every reference.
- **`cancel`** takes exactly one of `requestId` (the whole request) or `referenceId` (one child), plus its command
  time. Whole-request cancellation selects all active references transactionally; for a season this is every active
  episode child, not one synthetic season job. A job with another active request reference or a playback owner
  continues unchanged. Otherwise it moves to `cancelled`, drops its progress and releases its private work reference
  under the last-owner/shared-work rule above. Cancelling an already cancelled scope is a successful no-op;
  completed references and jobs remain completed history.

An action/state conflict returns HTTP 409 `action_not_allowed` and the current records. Such a result is stored for
that command id, so losing and repeating the response cannot later apply the command to a different state.

## 4. Reads, lost responses and restarts

Hearth exposes reads by `commandId`, `requestId` and `jobId`, plus a household list returning the request references
needed to assemble seasons and history. The deployed job-read envelope remains exactly:

```json
{
  "denJobs":{"version":1,"targetResolution":1,"minimumClientGeneration":1,"cutoverId":"cut_7Qm2","phase":"active"},
  "records":{"requests":[],"references":[],"jobs":[]},
  "targets":[]
}
```

`records` is the unchanged Core-validated records object: it has exactly `requests`, `references` and `jobs`, whose
member shapes do not change. `targets` is an additive top-level companion outside `records`; it contains exactly the
descriptors needed by the returned request and job records in the selected display locale. It MUST NOT be inserted
inside `records` or any command result, request, request-reference or job record. This same outer placement applies
to the household list, a request-scoped read, a job-scoped read and the records returned when reading a command
result. Command-result identity and result fields retain their existing semantics; its associated records use the
envelope above. Private work records, adoption records and migration receipts are never members of a client read. A
caller that loses a response repeats the exact command or reads its command id. It MUST NOT invent a second command
merely because the first response was lost.

Command results, records, progress and the marker are ordinary durable Hearth state. On restart Hearth loads them
before accepting commands or scheduling. It resumes an active job with the same `jobId` and attempt. External work
is addressed with a stable operation id stored before the call; retrying transport with that operation id reconciles
the same work rather than creating a second job.

## 5. One-time conversion and scheduler cutover

The cutover marker is owned and written only by Hearth. The marker durably records both fence acknowledgements and
conversion state; an acknowledgement is never inferred from service reachability:

```json
{
  "cutoverId":"cut_7Qm2",
  "phase":"active",
  "minimumClientGeneration":1,
  "legacySnapshotRevision":"legacy_rev_42",
  "fences":{"edge":{"state":"acknowledged","at":1796200900000},"legacyScheduler":{"state":"acknowledged","at":1796200950000}},
  "conversion":{"state":"committed","receiptHash":"eeb4a7…"},
  "activatedAt":1796201000000
}
```

Its phases are `legacy`, `freezing` and `active`, and transition only forward. `legacy` may be represented by no
marker. The coordinated release proceeds as follows:

1. Compatible Hearth and Edge builds are deployed and the controlled Apple TV is updated while `legacy` still
   owns execution. New job mutations are not yet offered.
2. Hearth creates one durable `cutoverId` in `freezing` with `edge` and `legacyScheduler` fences `pending`. This
   transition immediately removes legacy scheduler authority. Edge fences every household mutation from an older
   client and every legacy queue mutation; Hearth fences legacy provider commands. Each service drains commands
   accepted before its fence and durably acknowledges the same cutover id. A crash preserves each acknowledgement;
   neither scheduler may begin work while either is pending or while conversion is pending.
3. Only after both acknowledgements, Hearth reads the named final frozen legacy revision and converts it in one
   durable commit. That commit installs the requests, references, jobs, target descriptors, work references, per-row migration receipts,
   adoption records and `active` marker with `conversion.state=committed`. The marker's `receiptHash` covers the
   ordered receipts, so restart can distinguish an installed conversion from an uncommitted attempt.
4. Only `active` authorizes Hearth's scheduler and v1 commands. The old scheduler and mutations are never
   re-enabled. A crash in `freezing` rolls forward using the same cutover id; replaying conversion returns the stored
   map and cannot allocate another job.

The barrier makes an accepted legacy provider command finish before Hearth begins and prevents two schedulers from
operating one item. There is no dual-write interval. A failed deployment may leave a read-only maintenance window,
but it cannot restore the old writer after `freezing` or run both schedulers.

### What converts

The conversion input is the final library-v4 snapshot itself: schema-2 `set:download:<content>` rows, the
`set:download-lease` row, and durable probe receipts captured during the frozen barrier. The old Hearth `/wanted`
file, when configured, contains per-install items with one episode `key`, `season`, `episode`, retry schedule and
search inputs; it neither groups items nor records whether a season button or an episode button created a row.
It may confirm the frozen search state of the same exhausted rows, but cannot create another request or widen one
to a season. The conversion does not contain a
made-up `legacyState`, `requestGroup`, caller-supplied allocation table or reconstructed client object. Hearth
validates and interprets the exact library-v4 §17 values and stamps:

- a row with `queuedAt` and `release`, but no completed/active receipt, is `queued`;
- a live release whose frozen probe receipt is `preparing` is `active` and gets one adoption record;
- a live row with `exhausted` and no `release` is `wanted`;
- a live row with `announced`, or a frozen `ready` probe receipt, is `completed`; and
- a tombstone holding only `removed` is `cancelled`. Values older than `removed` have already been removed by the
  library-v4 merge and cannot be resurrected by conversion.

The final snapshot produces the following durable meaning:

- a queued film or episode becomes an active request/reference and a `queued` job;
- a live item known to be in progress becomes an active request/reference and an `active` job whose shared work has
  one adoption allowance;
- an exhausted entry without a release and every durable `/wanted` episode becomes a `wanted` job;
- every legacy TV row becomes exactly one episode request, because neither library-v4 nor `/wanted` durably records
  broader season intent; no later discovery appends to it;
- a ready/announced entry becomes a `completed` job and completed request reference; and
- a removal/cancellation becomes cancelled request history. It is not resurrected merely because provider work is
  still visible.

For each film row Hearth creates one film request, and for each TV row it creates one episode request. The request
source key is `direct:<row-name>`; reference, job and work-reference source keys are the exact row name. A row name
and the frozen `cutoverId` are stable conversion inputs.

Before creating any provider operation, Hearth decodes the real durable `release.identity` from every queued or
active row and partitions those rows by exact identity. It creates one private neutral work record per partition and
one independent work reference per member job. Work, adoption and provider-operation source keys are
`release:<identity>`; their ids use the same domain-separated deterministic allocator:
`prefix + "_" + first16hex(SHA-256(JCS([prefix, cutoverId, sourceKey])))`. Thus two episodes naming one legacy
season release commit one work record, two work references and at most one adoption operation. The legacy identity
is used only inside the uncommitted conversion calculation and server execution handoff; it is not stored in the
neutral graph or exposed by the post-cutover client contract. Completed, cancelled and wanted rows need no live
work reference.

Allocation is Hearth-owned: clients and conversion inputs never supply output ids (the expected vector output
asserts them). Re-running before commit yields the same entire graph, and after commit returns the stored receipts.
Requests, references, jobs, target descriptors, works, work references, adoption records, receipts and the `active` marker are one
commit, so the new scheduler cannot observe a job before its shared-work ownership exists.

Conversion installs one descriptor for every converted target, including `completed` and `cancelled` history. It
derives neutral TMDB content/video identities from the validated frozen row coordinate and uses display facts from
that row. When those facts cannot be re-resolved, the trusted Edge cutover may hand Hearth a validated presentation
keyed by the exact source row name and frozen snapshot revision; it contains only presentation fields and cannot
replace identities or targets. A title-less tombstone uses a generic display name rather than invented metadata.
Descriptor installation is part of the same single conversion commit as the graph and marker.

Each migration receipt names the source row and snapshot revision, its neutral classification and the exact
request/reference/job/work/work-reference/adoption ids (nullable when no live work or adoption exists). Conversion
preserves targets, the exact requested episode set, original `queuedAt` (or the tombstone stamp), cancellation and
completed history. Receipts remain private Hearth recovery state and are not returned through job reads. It
deliberately discards the distributed lease and its clocks, release identity and ticket, temporary URLs and proxy
headers, tried/candidate/ranking data, retries/backoff, race entries and stage, reannounce flags, provider polling
answers, progress/rate/ETA/seeds/peers, and local scheduler clocks. These are execution mechanics, not user intent.
Proxy headers and live probe figures were never library-v4 row values; conversion does not invent them when they are
absent. The vectors' discarded stored-field list contains only values actually present in its exact legacy rows.

An in-progress conversion work record gets one durable adoption operation with state `pending`, `in_flight` or `consumed`.
Before its only logical recheck-or-restart, Hearth stores `in_flight` and a stable operation id. A lost response or
restart repeats/reconciles that operation id and the same work. Once the result is known it atomically stores
`consumed` and the response; repeating adoption returns that stored response without another provider operation.
It never grants another adoption operation. Ordinary later user retry follows §3 and is not a second cutover
adoption. A crash before the conversion commit leaves `conversion.state=pending` and rolls forward from the same
snapshot/cutover; a crash after it observes the committed marker and receipts and performs no allocations.

## 6. Vectors

`../vectors/hearth-jobs-v1.json` is executable evidence for the record shapes and actions, whole-request and
per-reference cancellation, per-episode season start/retry/cancel idempotency, lost responses and restarts, exact
library-v4 queued/wanted/completed/cancelled rows, conservative direct-episode conversion, explicit-season
expansion, deterministic shared-work allocation and migration receipts, discarded execution fields, explicit fence
acknowledgement/replay, old-client and stale-Web gates, legacy `/wanted` refusal, one connected authenticated
empty-source resolution/start/read journey, authoritative unavailable/unaired season registration, locale-stable
targets, the exact list/request/job/command-read descriptor companion placement,
converted completed/cancelled descriptors, provider-field exclusion, repeated one-work adoption response, and
request/playback/work last-owner cancellation. Validate it with
`python3 tools/validate_hearth_jobs.py`.
