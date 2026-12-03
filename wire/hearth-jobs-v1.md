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
{"denJobs":{"version":1,"minimumClientGeneration":1,"cutoverId":"cut_7Qm2","phase":"active"}}
```

The identifiers in this contract are non-empty opaque strings. Callers compare an identifier only for equality and
MUST NOT parse, derive or substitute it. In particular, job, command, request, reference, work and cutover ids are
not content ids, source-option ids, release identities, playback-session ids, continuity ids or media URLs.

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
contract and remains opaque here. Request status is `active`, `completed` or `cancelled`. A season stays one request
and gains a request reference for each episode: an unaired or unresolved episode may have a `wanted` job while a
sibling is active or completed. Discovery of another episode appends a reference to that same request; it does not
replace the request or its prior history.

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

### Work references

Hearth may let several jobs share provider work, such as episodes in one season release. It records each membership
as a private durable **work reference** containing opaque `workId`, `workReferenceId` and `jobId`. None is a provider
release identity and none is returned in the client job projection.

Cancelling a request reference cancels a job only when that job has no other active request reference. Cancelling a
job releases its work reference. Hearth may cancel the underlying provider work only when no active work reference
remains. Thus cancelling one episode never cancels shared work still needed by a sibling. Completion releases or
completes the references by the same rule.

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

- **`start`** takes `kind` and `target`. It creates a request, request reference and `queued` job. A season start
  creates the one season request and its currently known episode references/jobs; unavailable episodes are `wanted`.
  Hearth may attach another request for the same target to an existing non-cancelled job, but this does not merge the
  request histories.
- **`retry`** takes `jobId` and an active `referenceId`. It is accepted only when the job advertises `retry`. It
  keeps `jobId`, advances `attempt`, clears progress, moves to `queued` and preserves every reference.
- **`cancel`** takes either `requestId` (the whole request) or `referenceId` (one child). It marks the selected
  active references cancelled. A job with another active request reference continues unchanged. Otherwise it moves
  to `cancelled`, drops its progress and releases its private work reference under the shared-work rule above.
  Cancelling an already cancelled scope is a successful no-op; completed history is never rewritten as cancelled.

An action/state conflict returns HTTP 409 `action_not_allowed` and the current records. Such a result is stored for
that command id, so losing and repeating the response cannot later apply the command to a different state.

## 4. Reads, lost responses and restarts

Hearth exposes reads by `commandId`, `requestId` and `jobId`, plus a household list returning the request references
needed to assemble seasons and history. A caller that loses a response repeats the exact command or reads its
command id. It MUST NOT invent a second command merely because the first response was lost.

Command results, records, progress and the marker are ordinary durable Hearth state. On restart Hearth loads them
before accepting commands or scheduling. It resumes an active job with the same `jobId` and attempt. External work
is addressed with a stable operation id stored before the call; retrying transport with that operation id reconciles
the same work rather than creating a second job.

## 5. One-time conversion and scheduler cutover

The cutover marker is owned and written only by Hearth:

```json
{
  "cutoverId":"cut_7Qm2",
  "phase":"active",
  "minimumClientGeneration":1,
  "legacySnapshotRevision":"legacy_rev_42",
  "activatedAt":1796201000000
}
```

Its phases are `legacy`, `freezing` and `active`, and transition only forward. `legacy` may be represented by no
marker. The coordinated release proceeds as follows:

1. Compatible Hearth and Edge builds are deployed and the controlled Apple TV is updated while `legacy` still
   owns execution. New job mutations are not yet offered.
2. Hearth creates one durable `cutoverId` in `freezing`. Edge fences every household mutation from an older client
   and every legacy queue mutation; Hearth fences legacy provider commands. Each service drains commands accepted
   before its fence and acknowledges the same cutover id. During this phase neither scheduler may begin work.
3. After both acknowledgements, Hearth reads the final frozen legacy revision and converts it in one durable commit.
   That commit installs the requests, references, jobs, work references, canonical conversion map and `active`
   marker together.
4. Only `active` authorizes Hearth's scheduler and v1 commands. The old scheduler and mutations are never
   re-enabled. A crash in `freezing` rolls forward using the same cutover id; replaying conversion returns the stored
   map and cannot allocate another job.

The barrier makes an accepted legacy provider command finish before Hearth begins and prevents two schedulers from
operating one item. There is no dual-write interval. A failed deployment may leave a read-only maintenance window,
but it cannot restore the old writer after `freezing` or run both schedulers.

### What converts

The final snapshot produces the following durable meaning:

- a queued film or episode becomes an active request/reference and a `queued` job;
- a live item known to be in progress becomes an active request/reference and an `active` job with one adoption
  allowance;
- an exhausted entry without a release and every durable `/wanted` episode becomes a `wanted` job;
- a season remains one season request with references to its queued, wanted, active or completed episode jobs;
- a ready/announced entry becomes a `completed` job and completed request reference; and
- a removal/cancellation becomes cancelled request history. It is not resurrected merely because provider work is
  still visible.

Conversion preserves targets, request grouping, original request time, cancellation and completed history. It
deliberately discards the distributed lease and its clocks, release identity and ticket, temporary URLs and proxy
headers, tried/candidate/ranking data, retries/backoff, race entries and stage, reannounce flags, provider polling
answers, progress/rate/ETA/seeds/peers, and local scheduler clocks. These are execution mechanics, not user intent.

An in-progress conversion job gets a durable adoption operation with state `pending`, `in_flight` or `consumed`.
Before its only logical recheck-or-restart, Hearth stores `in_flight` and a stable operation id. A lost response or
restart repeats/reconciles that operation id and the same job. Once the result is known it stores `consumed`; it
never grants another adoption operation. Ordinary later user retry follows §3 and is not a second cutover adoption.

## 6. Vectors

`../vectors/hearth-jobs-v1.json` is executable evidence for the record shapes and actions, start/retry/cancel
idempotency, lost responses and restarts, queued/wanted/active/completed/cancelled/season conversion, discarded
execution fields, marker replay, old-client and stale-Web gates, legacy `/wanted` refusal, adoption recovery, and
shared-work cancellation. Validate it with `python3 tools/validate_hearth_jobs.py`.
