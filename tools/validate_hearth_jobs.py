#!/usr/bin/env python3
import copy
import hashlib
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
LEGACY_VALUE_TYPES = {"bool", "int", "string", "strings"}
PRESENTATION_FIELDS = {"name", "videoTitle", "season", "episode", "artwork", "displayLocale"}
FORBIDDEN_TARGET_FIELDS = {
    "provider", "providerId", "release", "cache", "cached", "ticket", "url",
    "temporaryUrl", "poll", "polling", "rank", "ranking"}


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


def validate_content_identity(content):
    if not isinstance(content, dict) or set(content) != {"namespace", "type", "id"}:
        fail("invalid_target_identity")
    if not all(opaque(content[key]) for key in ("namespace", "type", "id")):
        fail("invalid_target_identity")


def validate_video_identity(identity, content):
    if not isinstance(identity, dict) or set(identity) != {"content", "id"}:
        fail("invalid_target_identity")
    validate_content_identity(identity["content"])
    if identity["content"] != content or not opaque(identity["id"]):
        fail("invalid_target_identity")


def validate_presentation(presentation, require_name=True):
    if not isinstance(presentation, dict) or not set(presentation) <= PRESENTATION_FIELDS:
        fail("invalid_target_presentation")
    if require_name and "name" not in presentation:
        fail("invalid_target_presentation")
    for key in ("name", "videoTitle", "displayLocale"):
        if key in presentation and not opaque(presentation[key]):
            fail("invalid_target_presentation")
    for key in ("season", "episode"):
        if key in presentation and (type(presentation[key]) is not int or presentation[key] < 0):
            fail("invalid_target_presentation")
    if "artwork" in presentation:
        artwork = presentation["artwork"]
        if not isinstance(artwork, dict) or not artwork or not all(
            opaque(key) and opaque(value) for key, value in artwork.items()
        ):
            fail("invalid_target_presentation")


def validate_target_descriptor(descriptor):
    if not isinstance(descriptor, dict):
        fail("invalid_target_descriptor")
    common = {"target", "content", "name", "displayLocale"}
    if not common <= set(descriptor) <= common | {"video", "group"} | PRESENTATION_FIELDS:
        fail("invalid_target_descriptor")
    validate_target(descriptor["target"])
    validate_content_identity(descriptor["content"])
    kind = descriptor["target"]["kind"]
    identity_key = "group" if kind == "season" else "video"
    if identity_key not in descriptor or ({"video", "group"} - {identity_key}) & set(descriptor):
        fail("invalid_target_descriptor")
    validate_video_identity(descriptor[identity_key], descriptor["content"])
    validate_presentation({key: descriptor[key] for key in descriptor if key in PRESENTATION_FIELDS})
    if FORBIDDEN_TARGET_FIELDS & set(walk_keys(descriptor)):
        fail("provider_target_field")


def target_key(authority, request):
    identity_key = "group" if request["kind"] == "season" else "video"
    return canonical([authority, request["kind"], request["content"], request[identity_key]])


def validate_resolve_request(request):
    if not isinstance(request, dict) or "kind" not in request or "content" not in request:
        fail("invalid_target_resolution")
    kind = request["kind"]
    identity_key = "group" if kind == "season" else "video"
    if kind not in TARGET_KINDS or set(request) != {"kind", "content", identity_key}:
        fail("invalid_target_resolution")
    validate_content_identity(request["content"])
    validate_video_identity(request[identity_key], request["content"])


def resolve_targets(vector):
    durable_targets = {}
    durable_descriptors = {}
    catalogs = {}
    results = []
    registrations = {}
    for registration in vector["registrations"]:
        validate_resolve_request(registration["request"])
        validate_target(registration["target"], registration["request"]["kind"])
        key = target_key(registration["authenticatedAuthority"], registration["request"])
        registrations[key] = registration
    for call in vector["calls"]:
        context = call["context"]
        request = call["request"]
        if set(context) != {"authenticatedAuthority", "displayLocale"}:
            fail("invalid_target_resolution")
        if not all(opaque(context[key]) for key in context):
            fail("invalid_target_resolution")
        validate_resolve_request(request)
        key = target_key(context["authenticatedAuthority"], request)
        registration = registrations[key]
        target = durable_targets.setdefault(registration["target"]["ref"], copy.deepcopy(registration["target"]))
        validate_target(target, request["kind"])
        metadata = registration["metadata"]
        if (
            not opaque(metadata["defaultLocale"])
            or not isinstance(metadata["presentations"], dict)
            or metadata["defaultLocale"] not in metadata["presentations"]
        ):
            fail("invalid_target_resolution")
        for locale, candidate in metadata["presentations"].items():
            if not opaque(locale) or "displayLocale" in candidate:
                fail("invalid_target_resolution")
            validate_presentation(candidate)
        localized = metadata["presentations"].get(
            context["displayLocale"], metadata["presentations"][metadata["defaultLocale"]]
        )
        presentation = copy.deepcopy(localized)
        presentation["displayLocale"] = context["displayLocale"]
        identity_key = "group" if request["kind"] == "season" else "video"
        descriptor = {
            "target": copy.deepcopy(target),
            "content": copy.deepcopy(request["content"]),
            identity_key: copy.deepcopy(request[identity_key]),
            **presentation,
        }
        validate_target_descriptor(descriptor)
        durable_descriptors[target["ref"]] = descriptor
        if request["kind"] == "season":
            catalog = metadata["catalog"]
            if not isinstance(catalog, list) or not catalog:
                fail("invalid_season_catalog")
            registered = []
            for entry in catalog:
                if set(entry) != {"video", "available", "target", "presentation"}:
                    fail("invalid_season_catalog")
                validate_video_identity(entry["video"], request["content"])
                validate_target(entry["target"], "episode")
                validate_presentation(entry["presentation"])
                if type(entry["available"]) is not bool:
                    fail("invalid_season_catalog")
                child = {
                    "target": copy.deepcopy(entry["target"]),
                    "content": copy.deepcopy(request["content"]),
                    "video": copy.deepcopy(entry["video"]),
                    **copy.deepcopy(entry["presentation"]),
                }
                validate_target_descriptor(child)
                durable_targets.setdefault(entry["target"]["ref"], copy.deepcopy(entry["target"]))
                durable_descriptors[entry["target"]["ref"]] = child
                registered.append({key: copy.deepcopy(entry[key]) for key in ("video", "available")})
            catalogs[target["ref"]] = registered
        results.append({"status": 200, "body": {"target": target, "descriptor": descriptor}})
    return {
        "results": results,
        "targets": list(durable_targets.values()),
        "descriptors": list(durable_descriptors.values()),
        "catalogs": catalogs,
    }


def validate_job_read(read):
    if set(read) != {"denJobs", "records", "targets"}:
        fail("invalid_job_read")
    if not isinstance(read["denJobs"], dict):
        fail("invalid_job_read")
    validate_store(read["records"])
    by_ref = {}
    for descriptor in read["targets"]:
        validate_target_descriptor(descriptor)
        ref = descriptor["target"]["ref"]
        if ref in by_ref:
            fail("invalid_job_read")
        by_ref[ref] = descriptor
    used = {
        record["target"]["ref"]
        for key in ("requests", "jobs")
        for record in read["records"][key]
    }
    if used != set(by_ref):
        fail("invalid_job_read")


def job_read(advertisement, records, descriptors):
    used = list(dict.fromkeys(
        record["target"]["ref"] for key in ("requests", "jobs") for record in records[key]
    ))
    read = {
        "denJobs": copy.deepcopy(advertisement["denJobs"]),
        "records": copy.deepcopy(records),
        "targets": [copy.deepcopy(descriptors[ref]) for ref in used],
    }
    validate_job_read(read)
    return read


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


def validate_work(work):
    if not isinstance(work, dict) or set(work) != {"workId", "state"}:
        fail()
    if not opaque(work["workId"]) or work["state"] not in {"queued", "active", "cancelled"}:
        fail()


def validate_work_reference(reference):
    if not isinstance(reference, dict) or set(reference) != {
        "workReferenceId", "workId", "jobId", "status"
    }:
        fail()
    if not all(opaque(reference[key]) for key in ("workReferenceId", "workId", "jobId")):
        fail()
    if reference["status"] not in {"active", "released"}:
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
        at = arguments["requestedAt"]
        self.requests[request_id] = {
            "requestId": request_id,
            "kind": arguments["kind"],
            "target": copy.deepcopy(arguments["target"]),
            "status": "active",
            "requestedAt": at,
        }
        children = allocation["children"]
        if arguments["kind"] != "season" and len(children) != 1:
            fail()
        reference_ids = []
        job_ids = []
        for child in children:
            if set(child) != {"referenceId", "jobId", "target", "state"}:
                fail()
            if child["state"] not in {"queued", "wanted"}:
                fail()
            validate_target(child["target"])
            if arguments["kind"] != "season" and child["target"] != arguments["target"]:
                fail()
            if arguments["kind"] == "season" and child["target"]["kind"] != "episode":
                fail()
            reference_id = child["referenceId"]
            job_id = child["jobId"]
            reference_ids.append(reference_id)
            job_ids.append(job_id)
            self.references[reference_id] = {
                "referenceId": reference_id,
                "requestId": request_id,
                "jobId": job_id,
                "status": "active",
            }
            self.jobs[job_id] = {
                "jobId": job_id,
                "target": copy.deepcopy(child["target"]),
                "state": child["state"],
                "attempt": 1,
                "actions": ["cancel"],
                "createdAt": at,
                "updatedAt": at,
            }
        return {
            "status": 200,
            "result": {
                "requestId": request_id,
                "referenceIds": reference_ids,
                "jobIds": job_ids,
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
        scope = set(arguments) - {"at"}
        if set(arguments) not in ({"referenceId", "at"}, {"requestId", "at"}):
            fail()
        if len(scope) != 1 or not timestamp(arguments["at"]):
            fail()
        if "requestId" in arguments:
            if arguments["requestId"] not in self.requests:
                return {"status": 409, "error": "action_not_allowed"}
            selected = [
                reference for reference in self.references.values()
                if reference["requestId"] == arguments["requestId"]
            ]
        else:
            reference = self.references.get(arguments["referenceId"])
            selected = [] if reference is None else [reference]
        if not selected:
            return {"status": 409, "error": "action_not_allowed"}
        cancelled_references = []
        cancelled_jobs = []
        affected_requests = set()
        affected_jobs = []
        for reference in selected:
            affected_requests.add(reference["requestId"])
            if reference["jobId"] not in affected_jobs:
                affected_jobs.append(reference["jobId"])
            if reference["status"] == "active":
                reference["status"] = "cancelled"
                cancelled_references.append(reference["referenceId"])
        for request_id in affected_requests:
            request = self.requests[request_id]
            request_references = [
                ref for ref in self.references.values() if ref["requestId"] == request["requestId"]
            ]
            if not any(ref["status"] == "active" for ref in request_references):
                request["status"] = (
                    "completed" if all(ref["status"] == "completed" for ref in request_references)
                    else "cancelled"
                )
        for job_id in affected_jobs:
            job = self.jobs[job_id]
            job_references = [ref for ref in self.references.values() if ref["jobId"] == job["jobId"]]
            if (
                not any(ref["status"] == "active" for ref in job_references)
                and job["state"] not in {"completed", "cancelled"}
            ):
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

    def append_episode(self, event):
        if set(event) != {"requestId", "referenceId", "jobId", "target", "state", "at"}:
            fail()
        request = self.requests.get(event["requestId"])
        if not request or request["kind"] != "season" or request["status"] != "active":
            fail("request_not_season")
        validate_target(event["target"], "episode")
        if event["state"] not in {"queued", "wanted"} or not timestamp(event["at"]):
            fail()
        for reference in self.references.values():
            if reference["requestId"] != request["requestId"]:
                continue
            job = self.jobs[reference["jobId"]]
            if job["target"] == event["target"]:
                return {"referenceId": reference["referenceId"], "jobId": job["jobId"]}
        self.references[event["referenceId"]] = {
            "referenceId": event["referenceId"],
            "requestId": request["requestId"],
            "jobId": event["jobId"],
            "status": "active",
        }
        self.jobs[event["jobId"]] = {
            "jobId": event["jobId"],
            "target": copy.deepcopy(event["target"]),
            "state": event["state"],
            "attempt": 1,
            "actions": ["cancel"],
            "createdAt": event["at"],
            "updatedAt": event["at"],
        }
        return {"referenceId": event["referenceId"], "jobId": event["jobId"]}


def run_target_journey(vector, advertisement, cutover_id):
    resolution = resolve_targets(vector)
    descriptors = {item["target"]["ref"]: item for item in resolution["descriptors"]}
    registrations = {
        item["target"]["ref"]: item for item in vector["registrations"]
    }
    store = CommandStore({"requests": [], "references": [], "jobs": []}, vector["allocations"], cutover_id)
    starts = {}
    for case in vector["starts"]:
        command = case["command"]
        target = command["arguments"]["target"]
        if target["ref"] not in descriptors:
            result = {"status": 409, "error": "target_not_registered"}
        else:
            allocation = vector["allocations"][command["commandId"]]
            registration = registrations[target["ref"]]
            if command["arguments"]["kind"] == "season":
                expected_children = [
                    {
                        "target": entry["target"],
                        "state": "queued" if entry["available"] else "wanted",
                    }
                    for entry in registration["metadata"]["catalog"]
                ]
                actual_children = [
                    {"target": child["target"], "state": child["state"]}
                    for child in allocation["children"]
                ]
                if actual_children != expected_children:
                    fail("season_catalog_not_consumed")
            elif registration["metadata"]["sources"] == [] and allocation["children"][0]["state"] != "wanted":
                fail("empty_source_not_wanted")
            result = store.execute(command)
        starts[case["name"]] = [result, result if result["status"] != 200 else store.execute(command)]

    snapshot = store.snapshot()

    def scoped_records(scope):
        if scope["kind"] == "list":
            return snapshot
        if scope["kind"] == "request":
            request_ids = {scope["requestId"]}
            references = [item for item in snapshot["references"] if item["requestId"] in request_ids]
            job_ids = {item["jobId"] for item in references}
        elif scope["kind"] == "job":
            job_ids = {scope["jobId"]}
            references = [item for item in snapshot["references"] if item["jobId"] in job_ids]
            request_ids = {item["requestId"] for item in references}
        else:
            result = starts[scope["start"]][0]["result"]
            request_ids = {result["requestId"]}
            job_ids = set(result["jobIds"])
            references = [
                item for item in snapshot["references"]
                if item["requestId"] in request_ids and item["jobId"] in job_ids
            ]
        return {
            "requests": [item for item in snapshot["requests"] if item["requestId"] in request_ids],
            "references": references,
            "jobs": [item for item in snapshot["jobs"] if item["jobId"] in job_ids],
        }

    reads = {
        scope["name"]: job_read(advertisement, scoped_records(scope), descriptors)
        for scope in vector["readScopes"]
    }
    return {"resolution": resolution, "starts": starts, "records": snapshot, "reads": reads}


def deterministic_id(prefix, cutover_id, source_key):
    digest = hashlib.sha256(canonical([prefix, cutover_id, source_key]).encode()).hexdigest()[:16]
    return f"{prefix}_{digest}"


def stamped_value(values, name):
    entry = values.get(name)
    return None if entry is None else next(iter(entry["value"].values()))


def validate_legacy_row(row):
    if not isinstance(row, dict) or set(row) != {"kind", "schema", "name", "values"}:
        fail("invalid_legacy_row")
    if row["kind"] != "set" or row["schema"] != 2 or not row["name"].startswith("download:"):
        fail("invalid_legacy_row")
    parts = row["name"].split(":")
    if len(parts) != 5 or parts[1] not in {"movie", "tv"}:
        fail("invalid_legacy_row")
    for entry in row["values"].values():
        if not isinstance(entry, dict) or set(entry) != {"value", "at"}:
            fail("invalid_legacy_row")
        if not isinstance(entry["value"], dict) or len(entry["value"]) != 1:
            fail("invalid_legacy_row")
        if next(iter(entry["value"])) not in LEGACY_VALUE_TYPES:
            fail("invalid_legacy_row")
        stamp = entry["at"]
        if not isinstance(stamp, list) or len(stamp) != 3 or not timestamp(stamp[0]):
            fail("invalid_legacy_row")
    return parts


def validate_legacy_lease(row):
    if not isinstance(row, dict) or set(row) != {"kind", "schema", "name", "values"}:
        fail("invalid_legacy_lease")
    if row["kind"] != "set" or row["schema"] != 2 or row["name"] != "download-lease":
        fail("invalid_legacy_lease")
    if set(row["values"]) != {"lease"}:
        fail("invalid_legacy_lease")
    lease = row["values"]["lease"]
    if set(lease) != {"value", "at"} or set(lease["value"]) != {"strings"}:
        fail("invalid_legacy_lease")
    if len(lease["value"]["strings"]) != 2 or len(lease["at"]) != 3:
        fail("invalid_legacy_lease")


def legacy_meaning(row, observations):
    parts = validate_legacy_row(row)
    values = row["values"]
    coordinate = ":".join(parts[1:])
    media_type, media_id, season, episode = parts[1:]
    if media_type == "movie":
        target = {"kind": "film", "ref": f"legacy-content:movie:{media_id}"}
        content = {"namespace": "tmdb", "type": "movie", "id": media_id}
        identity_key = "video"
        identity = {"content": content, "id": "movie"}
    else:
        target = {"kind": "episode", "ref": f"legacy-content:{coordinate}"}
        content = {"namespace": "tmdb", "type": "tv", "id": media_id}
        identity_key = "video"
        identity = {"content": content, "id": f"episode:{season}:{episode}"}
    request_key = f"direct:{row['name']}"
    request_target = target
    release = stamped_value(values, "release")
    release_identity = None
    if release is not None:
        try:
            parsed_release = json.loads(release)
        except (TypeError, json.JSONDecodeError):
            fail("invalid_legacy_row")
        if not isinstance(parsed_release, dict) or not opaque(parsed_release.get("identity")):
            fail("invalid_legacy_row")
        release_identity = parsed_release["identity"]
    exhausted = stamped_value(values, "exhausted") is True
    announced = stamped_value(values, "announced") is True
    queued_at = stamped_value(values, "queuedAt")
    if queued_at is None:
        if stamped_value(values, "removed") is not True:
            fail("invalid_legacy_row")
        state = "cancelled"
        requested_at = values["removed"]["at"][0]
    else:
        if not timestamp(queued_at) or not (release or exhausted):
            fail("invalid_legacy_row")
        requested_at = queued_at
        observation = observations.get(row["name"])
        if exhausted and release is None:
            state = "wanted"
        elif announced or (observation and observation["answer"]["kind"] == "ready"):
            state = "completed"
        elif observation and observation["answer"]["kind"] == "preparing":
            state = "active"
        else:
            state = "queued"
    return {
        "requestKey": request_key,
        "requestTarget": request_target,
        "target": target,
        "content": content,
        "identityKey": identity_key,
        "identity": identity,
        "state": state,
        "requestedAt": requested_at,
        "releaseIdentity": release_identity,
    }


def legacy_presentation(row):
    parts = row["name"].split(":")
    title = stamped_value(row["values"], "title")
    presentation = {"name": "Saved title", "displayLocale": "und"}
    if title is not None:
        try:
            parsed = json.loads(title)
        except (TypeError, json.JSONDecodeError):
            fail("invalid_legacy_row")
        if not isinstance(parsed, dict) or not opaque(parsed.get("title")):
            fail("invalid_legacy_row")
        presentation["name"] = parsed["title"]
    if parts[1] == "tv":
        presentation["season"] = int(parts[3])
        presentation["episode"] = int(parts[4])
    validate_presentation(presentation)
    return presentation


def convert(conversion):
    marker = conversion["marker"]
    if marker["phase"] != "freezing" or marker["conversion"] != {"state": "pending"}:
        fail()
    if {fence["state"] for fence in marker["fences"].values()} != {"acknowledged"}:
        fail("legacy_fence_not_acknowledged")
    validate_legacy_lease(conversion["legacyLeaseRow"])
    observations = {}
    for receipt in conversion["probeReceipts"]:
        if set(receipt) != {"rowName", "operationId", "observedAt", "answer"}:
            fail("invalid_probe_receipt")
        if (
            not opaque(receipt["rowName"])
            or not opaque(receipt["operationId"])
            or not timestamp(receipt["observedAt"])
            or receipt["answer"] not in ({"kind": "preparing"}, {"kind": "ready"})
            or receipt["rowName"] in observations
        ):
            fail("invalid_probe_receipt")
        observations[receipt["rowName"]] = receipt
    rows_by_name = {row["name"]: row for row in conversion["legacyRows"]}
    if len(rows_by_name) != len(conversion["legacyRows"]):
        fail("invalid_legacy_row")
    edge_presentation = {}
    for handoff in conversion.get("edgePresentation", []):
        if set(handoff) != {"sourceName", "sourceRevision", "presentation"}:
            fail("invalid_edge_presentation")
        source_name = handoff["sourceName"]
        if (
            source_name not in rows_by_name
            or handoff["sourceRevision"] != conversion["legacySnapshotRevision"]
            or source_name in edge_presentation
        ):
            fail("invalid_edge_presentation")
        validate_presentation(handoff["presentation"])
        parts = source_name.split(":")
        coordinates = handoff["presentation"]
        if parts[1] == "tv" and (
            coordinates.get("season", int(parts[3])) != int(parts[3])
            or coordinates.get("episode", int(parts[4])) != int(parts[4])
        ):
            fail("invalid_edge_presentation")
        if parts[1] == "movie" and ({"season", "episode"} & set(coordinates)):
            fail("invalid_edge_presentation")
        edge_presentation[source_name] = copy.deepcopy(handoff["presentation"])
    items = []
    groups = {}
    work_groups = {}
    jobs = []
    targets = []
    references = []
    works = []
    work_references = []
    adoptions = []
    receipts = []
    cutover_id = marker["cutoverId"]
    for row in sorted(conversion["legacyRows"], key=lambda item: item["name"]):
        meaning = legacy_meaning(row, observations)
        meaning["sourceName"] = row["name"]
        meaning["presentation"] = edge_presentation.get(row["name"], legacy_presentation(row))
        items.append(meaning)
        groups.setdefault(meaning["requestKey"], []).append(meaning)
        if meaning["state"] in {"queued", "active"}:
            if meaning["releaseIdentity"] is None:
                fail("active_legacy_work_missing_release")
            work_key = f"release:{meaning['releaseIdentity']}"
            meaning["workKey"] = work_key
            work_groups.setdefault(work_key, []).append(meaning)
    adoption_by_work = {}
    for work_key, members in work_groups.items():
        work_id = deterministic_id("work", cutover_id, work_key)
        state = "active" if any(item["state"] == "active" for item in members) else "queued"
        works.append({"workId": work_id, "state": state})
        if state == "active":
            adoption_id = deterministic_id("adopt", cutover_id, work_key)
            adoption_by_work[work_id] = adoption_id
            adoptions.append({
                "adoptionId": adoption_id,
                "workId": work_id,
                "state": "pending",
                "operationId": deterministic_id("op", cutover_id, work_key),
            })
    for meaning in items:
        row_name = meaning["sourceName"]
        request_id = deterministic_id("req", cutover_id, meaning["requestKey"])
        job_id = deterministic_id("job", cutover_id, row_name)
        reference_id = deterministic_id("ref", cutover_id, row_name)
        state = meaning["state"]
        references.append({
            "referenceId": reference_id,
            "requestId": request_id,
            "jobId": job_id,
            "status": state if state in {"completed", "cancelled"} else "active",
        })
        jobs.append({
            "jobId": job_id,
            "target": meaning["target"],
            "state": state,
            "attempt": 1,
            "actions": copy.deepcopy(ACTIONS[state]),
            "createdAt": meaning["requestedAt"],
            "updatedAt": conversion["activatedAt"],
        })
        descriptor = {
            "target": copy.deepcopy(meaning["target"]),
            "content": copy.deepcopy(meaning["content"]),
            meaning["identityKey"]: copy.deepcopy(meaning["identity"]),
            **copy.deepcopy(meaning["presentation"]),
        }
        validate_target_descriptor(descriptor)
        targets.append(descriptor)
        work_id = None
        work_reference_id = None
        adoption_id = None
        if "workKey" in meaning:
            work_id = deterministic_id("work", cutover_id, meaning["workKey"])
            work_reference_id = deterministic_id("wref", cutover_id, row_name)
            work_references.append({
                "workReferenceId": work_reference_id,
                "workId": work_id,
                "jobId": job_id,
                "status": "active",
            })
            adoption_id = adoption_by_work.get(work_id)
        receipts.append({
            "sourceName": row_name,
            "sourceRevision": conversion["legacySnapshotRevision"],
            "classification": state,
            "requestId": request_id,
            "referenceId": reference_id,
            "jobId": job_id,
            "workId": work_id,
            "workReferenceId": work_reference_id,
            "adoptionId": adoption_id,
        })
    requests = []
    for request_key, items in groups.items():
        statuses = {item["state"] for item in items}
        if statuses & {"queued", "wanted", "active"}:
            request_status = "active"
        elif statuses == {"completed"}:
            request_status = "completed"
        else:
            request_status = "cancelled"
        target = items[0]["requestTarget"]
        requests.append({
            "requestId": deterministic_id("req", cutover_id, request_key),
            "kind": target["kind"],
            "target": target,
            "status": request_status,
            "requestedAt": min(item["requestedAt"] for item in items),
        })
    receipts.sort(key=lambda receipt: receipt["sourceName"])
    receipt_hash = hashlib.sha256(canonical(receipts).encode()).hexdigest()
    return {
        "marker": {
            "cutoverId": cutover_id,
            "phase": "active",
            "minimumClientGeneration": marker["minimumClientGeneration"],
            "legacySnapshotRevision": conversion["legacySnapshotRevision"],
            "fences": copy.deepcopy(marker["fences"]),
            "conversion": {"state": "committed", "receiptHash": receipt_hash},
            "activatedAt": conversion["activatedAt"],
        },
        "requests": requests,
        "references": references,
        "jobs": jobs,
        "targets": targets,
        "works": works,
        "workReferences": work_references,
        "adoptions": adoptions,
        "migrationReceipts": receipts,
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
            adoption["response"] = copy.deepcopy(step["response"])
        elif event == "repeat_adoption":
            operation_id = replacement_operation_id or step["operationId"]
            if operation_id != adoption["operationId"]:
                fail("second_adoption_operation")
        else:
            fail()
        if replacement_operation_id is None and adoption != step["expected"]:
            fail()
    return adoption


def migration_shared_work_results(vector, conversion):
    references = {
        reference["jobId"]: copy.deepcopy(reference)
        for reference in conversion["workReferences"]
    }
    receipts = {receipt["sourceName"]: receipt for receipt in conversion["migrationReceipts"]}
    works = {work["workId"]: copy.deepcopy(work) for work in conversion["works"]}
    results = []
    for cancellation in vector["cancellations"]:
        receipt = receipts[cancellation["sourceName"]]
        reference = references[receipt["jobId"]]
        reference["status"] = "released"
        active = sorted(
            item["workReferenceId"] for item in references.values()
            if item["workId"] == reference["workId"] and item["status"] == "active"
        )
        cancel = not active
        if cancel:
            works[reference["workId"]]["state"] = "cancelled"
        results.append({
            "releasedWorkReference": reference["workReferenceId"],
            "cancelProviderWork": cancel,
            "remainingActiveWorkReferences": active,
        })
    return results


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


def fence_results(vector, conversion):
    marker = copy.deepcopy(vector["initial"])
    results = []
    for step in vector["steps"]:
        event = step["event"]
        if event == "begin_freezing":
            marker["phase"] = "freezing"
            marker["fences"] = {
                "edge": {"state": "pending"},
                "legacyScheduler": {"state": "pending"},
            }
            marker["conversion"] = {"state": "pending"}
        elif event in {"ack_edge", "ack_legacy_scheduler"}:
            name = "edge" if event == "ack_edge" else "legacyScheduler"
            marker["fences"][name] = {"state": "acknowledged", "at": step["at"]}
        elif event == "hearth_restart":
            pass
        elif event == "commit_conversion_and_activate":
            if any(fence["state"] != "acknowledged" for fence in marker["fences"].values()):
                fail("legacy_fence_not_acknowledged")
            candidate = copy.deepcopy(conversion)
            candidate["marker"] = copy.deepcopy(marker)
            candidate["marker"]["minimumClientGeneration"] = conversion["marker"][
                "minimumClientGeneration"
            ]
            marker = convert(candidate)["marker"]
        elif event == "activate":
            fail("conversion_not_committed")
        else:
            fail()
        authority = {
            "legacyScheduler": marker["phase"] == "legacy",
            "hearthScheduler": marker["phase"] == "active",
        }
        results.append({"marker": copy.deepcopy(marker), "authority": authority})
    return results


def conversion_recovery_results(vector, conversion):
    candidate = None
    durable = None
    results = []
    for step in vector["steps"]:
        event = step["event"]
        allocated = False
        if event == "attempt_conversion":
            candidate = convert(conversion)
            allocated = True
        elif event == "crash_before_commit":
            candidate = None
        elif event == "restart_and_roll_forward":
            candidate = convert(conversion)
            allocated = True
        elif event == "commit":
            if candidate is None:
                fail()
            durable = copy.deepcopy(candidate)
        elif event == "restart_after_commit":
            candidate = None
        elif event == "repeat_conversion":
            if durable is None:
                fail()
        else:
            fail()
        visible = durable or candidate
        results.append({
            "durableState": "committed" if durable else "pending",
            "receiptHash": None if visible is None else visible["marker"]["conversion"]["receiptHash"],
            "requestIds": [] if visible is None else [item["requestId"] for item in visible["requests"]],
            "workIds": [] if visible is None else [item["workId"] for item in visible["works"]],
            "allocatedThisStep": allocated,
        })
    return results


def ownership_results(vector):
    jobs = {job["jobId"]: copy.deepcopy(job) for job in vector["initial"]["jobs"]}
    work_references = {
        reference["workReferenceId"]: copy.deepcopy(reference)
        for reference in vector["initial"]["workReferences"]
    }
    results = []
    for event in vector["events"]:
        job = jobs[event["jobId"]]
        released_work_reference = None
        if event["type"] == "cancel_request_reference":
            reference = next(
                ref for ref in job["requestReferences"]
                if ref["referenceId"] == event["referenceId"]
            )
            reference["status"] = "cancelled"
        elif event["type"] == "replace_playback_owner":
            job["playbackOwners"].remove(event["remove"])
            job["playbackOwners"].append(event["add"])
        elif event["type"] == "release_playback_owner":
            job["playbackOwners"].remove(event["owner"])
        else:
            fail()
        active_request = any(
            reference["status"] == "active" for reference in job["requestReferences"]
        )
        if not active_request and not job["playbackOwners"] and job["state"] != "completed":
            job["state"] = "cancelled"
            work_reference = work_references[job["workReferenceId"]]
            work_reference["status"] = "released"
            released_work_reference = work_reference["workReferenceId"]
        active_work = sorted(
            reference["workReferenceId"]
            for reference in work_references.values()
            if reference["status"] == "active"
        )
        results.append({
            "jobId": job["jobId"],
            "jobState": job["state"],
            "activePlaybackOwners": copy.deepcopy(job["playbackOwners"]),
            "releasedWorkReference": released_work_reference,
            "cancelProviderWork": not active_work,
            "remainingActiveWorkReferences": active_work,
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
    assert vectors["advertisement"] == {
        "denJobs": {
            "version": 1,
            "targetResolution": 1,
            "minimumClientGeneration": vectors["minimumClientGeneration"],
            "cutoverId": vectors["cutoverId"],
            "phase": "active",
        }
    }

    target_vector = vectors["targetJourney"]
    journey = run_target_journey(target_vector, vectors["advertisement"], vectors["cutoverId"])
    resolution = journey["resolution"]
    expected = target_vector["expected"]
    assert resolution["results"] == target_vector["expectedResults"]
    assert [item["ref"] for item in resolution["targets"]] == expected["targets"]
    assert list(resolution["catalogs"].values()) == [expected["seasonCatalog"]]
    assert resolution["results"][0]["body"]["target"] == resolution["results"][1]["body"]["target"]
    assert resolution["results"][0] == resolution["results"][2]
    assert resolution["results"][3] == resolution["results"][4]
    assert resolution["results"][0]["body"]["descriptor"]["displayLocale"] != (
        resolution["results"][1]["body"]["descriptor"]["displayLocale"]
    )
    assert all(item["metadata"]["sources"] == [] for item in target_vector["registrations"])
    assert all(pair == [expected["starts"][name]] * 2 for name, pair in journey["starts"].items())
    assert [item["jobId"] for item in journey["records"]["jobs"]] == expected["createdJobIds"]
    assert [item["jobId"] for item in journey["records"]["jobs"] if item["state"] == "wanted"] == (
        expected["wantedJobIds"]
    )
    assert list(journey["reads"]) == expected["readScopes"]
    assert all(set(read) == {"denJobs", "records", "targets"} for read in journey["reads"].values())
    assert all(read["denJobs"] == vectors["advertisement"]["denJobs"] for read in journey["reads"].values())
    assert {
        name: [descriptor["target"]["ref"] for descriptor in read["targets"]]
        for name, read in journey["reads"].items()
    } == expected["readTargets"]
    assert [item["jobId"] for item in journey["reads"]["list"]["records"]["jobs"]] == (
        expected["createdJobIds"]
    )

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
    for descriptor in converted["targets"]:
        validate_target_descriptor(descriptor)
    assert {descriptor["target"]["ref"] for descriptor in converted["targets"]} == {
        job["target"]["ref"] for job in converted["jobs"]
    }
    for work in converted["works"]:
        validate_work(work)
    for reference in converted["workReferences"]:
        validate_work_reference(reference)
    work_ids = {work["workId"] for work in converted["works"]}
    job_ids = {job["jobId"] for job in converted["jobs"]}
    assert len(work_ids) == len(converted["works"])
    assert len({reference["workReferenceId"] for reference in converted["workReferences"]}) == len(
        converted["workReferences"]
    )
    assert all(
        reference["workId"] in work_ids and reference["jobId"] in job_ids
        for reference in converted["workReferences"]
    )
    assert {item["state"] for item in converted["jobs"]} >= {
        "queued", "wanted", "active", "completed", "cancelled"
    }
    legacy_episode_requests = [
        request for request in converted["requests"]
        if request["target"]["ref"].startswith("legacy-content:tv:")
    ]
    assert legacy_episode_requests and all(request["kind"] == "episode" for request in legacy_episode_requests)
    forbidden = {
        "lease", "identity", "url", "proxyHeaders", "tried", "candidates", "retries",
        "race", "reannounced", "providerPoll", "progress", "rate", "eta", "seeds", "peers"
    }
    execution_state = {
        "requests": converted["requests"],
        "references": converted["references"],
        "jobs": converted["jobs"],
        "works": converted["works"],
        "workReferences": converted["workReferences"],
        "adoptions": converted["adoptions"],
        "targets": converted["targets"],
    }
    assert not forbidden & set(walk_keys(execution_state))
    assert not FORBIDDEN_TARGET_FIELDS & set(walk_keys(converted["targets"]))
    converted_by_state = {
        job["state"]: next(
            descriptor for descriptor in converted["targets"]
            if descriptor["target"] == job["target"]
        )
        for job in converted["jobs"]
    }
    assert "completed" in converted_by_state and "cancelled" in converted_by_state
    assert converted_by_state["cancelled"]["name"] == "Saved title"
    assert set(conversion["discardedStoredFields"]) == {
        "lease", "release.identity", "release.url", "tried", "candidates", "retries", "race",
        "reannounced", "progress"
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

    fence = vectors["legacyFenceTransitions"]
    assert fence_results(fence, conversion) == [step["expected"] for step in fence["steps"]]
    premature = vectors["legacyFencePrematureActivation"]
    try:
        fence_results(premature, conversion)
    except ValueError as error:
        assert str(error) == premature["steps"][-1]["expectedError"]
    else:
        raise AssertionError("conversion committed before both legacy fences acknowledged")
    uncommitted = vectors["legacyFenceUncommittedActivation"]
    try:
        fence_results(uncommitted, conversion)
    except ValueError as error:
        assert str(error) == uncommitted["steps"][-1]["expectedError"]
    else:
        raise AssertionError("Hearth activated after fences without conversion")

    recovery = vectors["conversionRecovery"]
    assert conversion_recovery_results(recovery, conversion) == [
        step["expected"] for step in recovery["steps"]
    ]
    reordered_conversion = copy.deepcopy(conversion)
    reordered_conversion["legacyRows"].reverse()
    assert convert(reordered_conversion) == converted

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
    assert len({request["requestId"] for request in shared["requests"]}) == 1
    assert len({request["jobId"] for request in shared["requests"]}) == len(shared["requests"])

    migrated_shared = vectors["migrationSharedReleaseCancellation"]
    migrated_receipts = {
        receipt["sourceName"]: receipt for receipt in converted["migrationReceipts"]
    }
    shared_receipts = [migrated_receipts[name] for name in migrated_shared["sourceNames"]]
    assert len({receipt["workId"] for receipt in shared_receipts}) == 1
    assert len({receipt["workReferenceId"] for receipt in shared_receipts}) == 2
    assert len({receipt["adoptionId"] for receipt in shared_receipts}) == 1
    assert migration_shared_work_results(migrated_shared, converted) == [
        cancellation["expected"] for cancellation in migrated_shared["cancellations"]
    ]

    expansion = vectors["seasonExpansion"]
    season_case = next(case for case in vectors["commandCases"] if case["name"] == expansion["commandCase"])
    season_store = CommandStore(season_case["initial"], season_case["allocations"], vectors["cutoverId"])
    season_store.execute(season_case["steps"][0]["command"])
    assert season_store.append_episode(expansion["event"]) == expansion["expected"]
    assert season_store.append_episode(expansion["event"]) == expansion["expected"]
    assert list(season_store.references) == expansion["finalReferenceIds"]
    converted_store = CommandStore(
        {key: converted[key] for key in ("requests", "references", "jobs")}, {}, vectors["cutoverId"]
    )
    direct_vector = vectors["directEpisodeConversion"]
    direct_receipt = migrated_receipts[direct_vector["sourceName"]]
    direct_request = next(
        request for request in converted["requests"]
        if request["requestId"] == direct_receipt["requestId"]
    )
    assert direct_request["kind"] == direct_vector["expectedKind"]
    assert sum(
        reference["requestId"] == direct_request["requestId"]
        for reference in converted["references"]
    ) == direct_vector["expectedReferenceCount"]
    rejected = copy.deepcopy(expansion["event"])
    rejected["requestId"] = direct_request["requestId"]
    try:
        converted_store.append_episode(rejected)
    except ValueError as error:
        assert str(error) == direct_vector["appendError"]
    else:
        raise AssertionError("a converted direct episode accepted season expansion")

    ownership = vectors["playbackOwnershipCancellation"]
    assert ownership_results(ownership) == [event["expected"] for event in ownership["events"]]

    for case in vectors["compatibility"]:
        assert gate(case, vectors["minimumClientGeneration"]) == case["expected"], case["name"]

    print(
        "hearth-jobs-v1: "
        f"{len(vectors['recordCases'])} states, {len(vectors['commandCases'])} command cases, "
        f"{len(converted['jobs'])} converted jobs, {len(converted['works'])} converted work operations, "
        f"{len(vectors['compatibility'])} cutover gates, "
        f"{len(ownership['events'])} ownership transitions"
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
