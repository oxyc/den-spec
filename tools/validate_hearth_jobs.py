#!/usr/bin/env python3
import copy
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/hearth-jobs-v1.json"
SAFE = 9_007_199_254_740_991
ACTIONS = {
    "queued": ["cancel"],
    "wanted": ["cancel"],
    "active": ["cancel"],
    "failed": ["retry", "cancel"],
    "completed": [],
    "cancelled": [],
}
TARGET_KINDS = {"film", "episode", "season"}
REFERENCE_STATES = {"active", "completed", "cancelled"}
LEGACY_ROUTES = {"wanted_replace", "legacy_queue_write", "legacy_provider_control"}


def fail(message="invalid_hearth_jobs"):
    raise ValueError(message)


def opaque(value):
    return isinstance(value, str) and bool(value)


def timestamp(value):
    return type(value) is int and 0 <= value <= SAFE


def validate_target(target, request_kind=None):
    if not isinstance(target, dict) or set(target) != {"kind", "ref"}:
        fail()
    if target["kind"] not in TARGET_KINDS or not opaque(target["ref"]):
        fail()
    if request_kind is not None and target["kind"] != request_kind:
        fail()


def validate_request(request):
    if not isinstance(request, dict) or set(request) != {
        "requestId", "kind", "target", "status", "requestedAt"
    }:
        fail()
    if not opaque(request["requestId"]) or request["kind"] not in TARGET_KINDS:
        fail()
    validate_target(request["target"], request["kind"])
    if request["status"] not in REFERENCE_STATES or not timestamp(request["requestedAt"]):
        fail()


def validate_reference(reference):
    if not isinstance(reference, dict) or set(reference) != {
        "referenceId", "requestId", "jobId", "status"
    }:
        fail()
    if not all(opaque(reference[key]) for key in ("referenceId", "requestId", "jobId")):
        fail()
    if reference["status"] not in REFERENCE_STATES:
        fail()


def validate_job(job):
    required = {"jobId", "target", "state", "attempt", "actions", "createdAt", "updatedAt"}
    if not isinstance(job, dict) or not required <= set(job) <= required | {"progress"}:
        fail()
    if not opaque(job["jobId"]):
        fail()
    validate_target(job["target"])
    if job["state"] not in ACTIONS or job["actions"] != ACTIONS[job["state"]]:
        fail()
    if type(job["attempt"]) is not int or job["attempt"] < 1:
        fail()
    if not timestamp(job["createdAt"]) or not timestamp(job["updatedAt"]):
        fail()
    if job["updatedAt"] < job["createdAt"]:
        fail()
    if "progress" in job:
        progress = job["progress"]
        if job["state"] not in {"active", "failed", "completed"}:
            fail()
        if not isinstance(progress, dict) or not {"completedBytes"} <= set(progress) <= {
            "completedBytes", "totalBytes"
        }:
            fail()
        completed = progress["completedBytes"]
        if not timestamp(completed):
            fail()
        if "totalBytes" in progress:
            total = progress["totalBytes"]
            if type(total) is not int or not 1 <= total <= SAFE or completed > total:
                fail()


def validate_store(store):
    if set(store) != {"requests", "references", "jobs"}:
        fail()
    for request in store["requests"]:
        validate_request(request)
    for reference in store["references"]:
        validate_reference(reference)
    for job in store["jobs"]:
        validate_job(job)
    requests = {record["requestId"] for record in store["requests"]}
    jobs = {record["jobId"] for record in store["jobs"]}
    if len(requests) != len(store["requests"]) or len(jobs) != len(store["jobs"]):
        fail()
    reference_ids = {record["referenceId"] for record in store["references"]}
    if len(reference_ids) != len(store["references"]):
        fail()
    for reference in store["references"]:
        if reference["requestId"] not in requests or reference["jobId"] not in jobs:
            fail()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class CommandStore:
    def __init__(self, initial, allocations, cutover_id):
        validate_store(initial)
        self.requests = {item["requestId"]: copy.deepcopy(item) for item in initial["requests"]}
        self.references = {item["referenceId"]: copy.deepcopy(item) for item in initial["references"]}
        self.jobs = {item["jobId"]: copy.deepcopy(item) for item in initial["jobs"]}
        self.allocations = allocations
        self.cutover_id = cutover_id
        self.commands = {}

    def snapshot(self):
        return {
            "requests": list(self.requests.values()),
            "references": list(self.references.values()),
            "jobs": list(self.jobs.values()),
        }

    def execute(self, command):
        if not isinstance(command, dict) or set(command) != {
            "commandId", "cutoverId", "type", "arguments"
        }:
            fail()
        command_id = command["commandId"]
        if not opaque(command_id) or command["type"] not in {"start", "retry", "cancel"}:
            fail()
        encoded = canonical(command)
        previous = self.commands.get(command_id)
        if previous:
            if previous[0] != encoded:
                return {"status": 409, "error": "command_id_conflict"}
            return copy.deepcopy(previous[1])
        if command["cutoverId"] != self.cutover_id:
            result = {"status": 409, "error": "cutover_changed"}
        elif command["type"] == "start":
            result = self._start(command_id, command["arguments"])
        elif command["type"] == "retry":
            result = self._retry(command["arguments"])
        else:
            result = self._cancel(command["arguments"])
        self.commands[command_id] = (encoded, copy.deepcopy(result))
        return result

    def _start(self, command_id, arguments):
        if set(arguments) != {"kind", "target", "requestedAt"}:
            fail()
        validate_target(arguments["target"], arguments["kind"])
        if not timestamp(arguments["requestedAt"]):
            fail()
        allocation = self.allocations[command_id]
        request_id = allocation["requestId"]
        reference_id = allocation["referenceId"]
        job_id = allocation["jobId"]
        at = arguments["requestedAt"]
        self.requests[request_id] = {
            "requestId": request_id,
            "kind": arguments["kind"],
            "target": copy.deepcopy(arguments["target"]),
            "status": "active",
            "requestedAt": at,
        }
        self.references[reference_id] = {
            "referenceId": reference_id,
            "requestId": request_id,
            "jobId": job_id,
            "status": "active",
        }
        self.jobs[job_id] = {
            "jobId": job_id,
            "target": copy.deepcopy(arguments["target"]),
            "state": "queued",
            "attempt": 1,
            "actions": ["cancel"],
            "createdAt": at,
            "updatedAt": at,
        }
        return {
            "status": 200,
            "result": {
                "requestId": request_id,
                "referenceIds": [reference_id],
                "jobIds": [job_id],
            },
        }

    def _retry(self, arguments):
        if set(arguments) != {"jobId", "referenceId", "at"} or not timestamp(arguments["at"]):
            fail()
        job = self.jobs.get(arguments["jobId"])
        reference = self.references.get(arguments["referenceId"])
        if (
            not job
            or not reference
            or reference["jobId"] != job["jobId"]
            or reference["status"] != "active"
            or "retry" not in job["actions"]
        ):
            return {"status": 409, "error": "action_not_allowed"}
        job["state"] = "queued"
        job["attempt"] += 1
        job["actions"] = ["cancel"]
        job["updatedAt"] = arguments["at"]
        job.pop("progress", None)
        return {"status": 200, "result": {"jobId": job["jobId"], "attempt": job["attempt"]}}

    def _cancel(self, arguments):
        if set(arguments) != {"referenceId", "at"} or not timestamp(arguments["at"]):
            fail()
        selected = self.references.get(arguments["referenceId"])
        if not selected:
            return {"status": 409, "error": "action_not_allowed"}
        cancelled_references = []
        cancelled_jobs = []
        if selected["status"] == "active":
            selected["status"] = "cancelled"
            cancelled_references.append(selected["referenceId"])
            request = self.requests[selected["requestId"]]
            request_references = [
                ref for ref in self.references.values() if ref["requestId"] == request["requestId"]
            ]
            if not any(ref["status"] == "active" for ref in request_references):
                request["status"] = (
                    "completed" if all(ref["status"] == "completed" for ref in request_references)
                    else "cancelled"
                )
            job = self.jobs[selected["jobId"]]
            job_references = [ref for ref in self.references.values() if ref["jobId"] == job["jobId"]]
            if not any(ref["status"] == "active" for ref in job_references) and job["state"] != "completed":
                job["state"] = "cancelled"
                job["actions"] = []
                job["updatedAt"] = arguments["at"]
                job.pop("progress", None)
                cancelled_jobs.append(job["jobId"])
        return {
            "status": 200,
            "result": {
                "cancelledReferenceIds": cancelled_references,
                "cancelledJobIds": cancelled_jobs,
            },
        }


def convert(conversion):
    if conversion["marker"]["phase"] != "freezing":
        fail()
    allocations = conversion["allocations"]
    groups = {}
    jobs = []
    references = []
    adoptions = []
    state_map = {
        "queued": "queued",
        "wanted": "wanted",
        "active": "active",
        "completed": "completed",
        "cancelled": "cancelled",
    }
    for item in conversion["legacyItems"]:
        group = item["requestGroup"]
        groups.setdefault(group, []).append(item)
        state = state_map[item["legacyState"]]
        job_id = allocations["jobs"][item["legacyId"]]
        reference_status = state if state in {"completed", "cancelled"} else "active"
        references.append({
            "referenceId": allocations["references"][item["legacyId"]],
            "requestId": allocations["requests"][group],
            "jobId": job_id,
            "status": reference_status,
        })
        jobs.append({
            "jobId": job_id,
            "target": copy.deepcopy(item["target"]),
            "state": state,
            "attempt": 1,
            "actions": copy.deepcopy(ACTIONS[state]),
            "createdAt": item["requestedAt"],
            "updatedAt": conversion["activatedAt"],
        })
        if state == "active":
            allocated = allocations["adoptions"][item["legacyId"]]
            adoptions.append({
                "adoptionId": allocated["adoptionId"],
                "jobId": job_id,
                "state": "pending",
                "operationId": allocated["operationId"],
            })
    requests = []
    for group, items in groups.items():
        first = items[0]
        request_target = copy.deepcopy(first.get("requestTarget", first["target"]))
        statuses = {item["legacyState"] for item in items}
        if statuses & {"queued", "wanted", "active"}:
            request_status = "active"
        elif statuses == {"completed"}:
            request_status = "completed"
        else:
            request_status = "cancelled"
        requests.append({
            "requestId": allocations["requests"][group],
            "kind": request_target["kind"],
            "target": request_target,
            "status": request_status,
            "requestedAt": min(item["requestedAt"] for item in items),
        })
    return {
        "marker": {
            "cutoverId": conversion["marker"]["cutoverId"],
            "phase": "active",
            "minimumClientGeneration": conversion["marker"]["minimumClientGeneration"],
            "legacySnapshotRevision": conversion["legacySnapshotRevision"],
            "activatedAt": conversion["activatedAt"],
        },
        "requests": requests,
        "references": references,
        "jobs": jobs,
        "adoptions": adoptions,
    }


def adoption_recovery(vector, replacement_operation_id=None):
    adoption = copy.deepcopy(vector["initial"])
    for step in vector["steps"]:
        event = step["event"]
        if event == "begin":
            adoption["state"] = "in_flight"
        elif event in {"response_lost", "hearth_restart"}:
            pass
        elif event == "reconcile_same_operation":
            operation_id = replacement_operation_id or step["operationId"]
            if operation_id != adoption["operationId"]:
                fail("second_adoption_operation")
            adoption["state"] = "consumed"
        else:
            fail()
        if replacement_operation_id is None and adoption != step["expected"]:
            fail()
    return adoption


def shared_work_results(vector):
    references = copy.deepcopy(vector["workReferences"])
    results = []
    for cancellation in vector["cancellations"]:
        selected = next(
            reference for reference in references if reference["jobId"] == cancellation["jobId"]
        )
        selected["status"] = "released"
        active = [
            reference["workReferenceId"]
            for reference in references
            if reference["status"] == "active"
        ]
        results.append({
            "releasedWorkReference": selected["workReferenceId"],
            "cancelProviderWork": not active,
            "remainingActiveWorkReferences": active,
        })
    return results


def gate(case, minimum):
    client = case["client"]
    if client["generation"] < minimum:
        if client["kind"] == "web":
            return {
                "status": 426,
                "body": {
                    "error": "client_reload_required",
                    "minimumClientGeneration": minimum,
                    "reload": True,
                },
            }
        return {
            "status": 426,
            "body": {"error": "client_update_required", "minimumClientGeneration": minimum},
        }
    if case["phase"] == "freezing" and case["mutation"]:
        return {"status": 503, "body": {"error": "jobs_cutover_in_progress"}}
    if case["phase"] == "active" and case["route"] in LEGACY_ROUTES and case["mutation"]:
        return {"status": 410, "body": {"error": "legacy_jobs_retired"}}
    return {"status": 200, "body": {"admitted": True}}


def main():
    vectors = json.loads(VECTORS.read_text())
    assert vectors["version"] == 1
    assert timestamp(vectors["minimumClientGeneration"])
    assert opaque(vectors["cutoverId"])

    states = set()
    for job in vectors["recordCases"]:
        validate_job(job)
        states.add(job["state"])
    assert states == set(ACTIONS)

    for case in vectors["commandCases"]:
        store = CommandStore(case["initial"], case.get("allocations", {}), vectors["cutoverId"])
        for step in case["steps"]:
            assert store.execute(step["command"]) == step["expected"], case["name"]
        snapshot = store.snapshot()
        validate_store(snapshot)
        assert snapshot == case["final"], case["name"]

    conversion = vectors["conversion"]
    converted = convert(conversion)
    assert converted == conversion["expected"]
    assert convert(conversion) == converted
    validate_store({key: converted[key] for key in ("requests", "references", "jobs")})
    assert {item["state"] for item in converted["jobs"]} >= {
        "queued", "wanted", "active", "completed", "cancelled"
    }
    assert any(request["kind"] == "season" for request in converted["requests"])
    forbidden = {
        "lease", "identity", "url", "proxyHeaders", "tried", "candidates", "retries",
        "race", "reannounced", "providerPoll", "progress", "rate", "eta", "seeds", "peers"
    }
    assert not forbidden & set(walk_keys(converted))
    assert set(conversion["discardedFields"]) >= {
        "lease", "release.identity", "release.url", "release.proxyHeaders", "tried", "candidates",
        "retries", "race", "reannounced", "providerPoll", "progress", "rate", "eta", "seeds", "peers"
    }

    adoption_recovery(vectors["adoptionRecovery"])
    try:
        adoption_recovery(
            vectors["adoptionRecovery"],
            vectors["adoptionRecovery"]["rejectedSecondOperationId"],
        )
    except ValueError as error:
        assert str(error) == "second_adoption_operation"
    else:
        raise AssertionError("a second adoption operation was accepted")

    authority = vectors["schedulerAuthority"]
    assert [entry["phase"] for entry in authority] == ["legacy", "freezing", "active"]
    assert all(not (entry["legacyScheduler"] and entry["hearthScheduler"]) for entry in authority)
    assert authority == [
        {"phase": "legacy", "legacyScheduler": True, "hearthScheduler": False, "mutations": "legacy_only"},
        {"phase": "freezing", "legacyScheduler": False, "hearthScheduler": False, "mutations": "none"},
        {"phase": "active", "legacyScheduler": False, "hearthScheduler": True, "mutations": "jobs_only"},
    ]

    shared = vectors["sharedWorkCancellation"]
    assert [result for result in shared_work_results(shared)] == [
        cancellation["expected"] for cancellation in shared["cancellations"]
    ]
    assert all(
        work_reference["workId"] == shared["workId"]
        for work_reference in shared["workReferences"]
    )

    for case in vectors["compatibility"]:
        assert gate(case, vectors["minimumClientGeneration"]) == case["expected"], case["name"]

    print(
        "hearth-jobs-v1: "
        f"{len(vectors['recordCases'])} states, {len(vectors['commandCases'])} command cases, "
        f"{len(converted['jobs'])} converted jobs, {len(vectors['compatibility'])} cutover gates"
    )
    return 0


def walk_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_keys(child)


if __name__ == "__main__":
    raise SystemExit(main())
