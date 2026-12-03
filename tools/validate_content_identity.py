#!/usr/bin/env python3
"""Reference checks for content-identity-v1 and its migration/policy fixtures."""
import base64
import json
import re
from pathlib import Path

VECTORS = Path(__file__).resolve().parents[1] / "vectors/content-identity-v1.json"
ADDON = re.compile(r"addon:[0-9a-f]{32}$")
EXTERNAL = re.compile(r"[a-z][a-z0-9.-]{0,63}$")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def key(prefix, identity):
    return prefix + base64.urlsafe_b64encode(canonical(identity)).decode().rstrip("=")


def content_valid(value):
    if not isinstance(value, dict) or set(value) != {"namespace", "type", "id"}:
        return False
    namespace, kind, ident = (value[name] for name in ("namespace", "type", "id"))
    if not all(isinstance(item, str) and item for item in (namespace, kind, ident)):
        return False
    if len(namespace.encode()) > 64 or len(kind.encode()) > 64 or len(ident.encode()) > 512:
        return False
    if not (ADDON.fullmatch(namespace) or EXTERNAL.fullmatch(namespace)):
        return False
    return namespace != "tmdb" or (kind in {"movie", "tv"} and re.fullmatch(r"[1-9][0-9]*", ident) is not None)


def video_valid(value):
    return (isinstance(value, dict) and set(value) == {"content", "id"}
            and content_valid(value["content"]) and isinstance(value["id"], str)
            and 0 < len(value["id"].encode()) <= 512)


def group_valid(value):
    return video_valid(value)


def migrate(legacy):
    content = {"namespace": "tmdb", "type": legacy["type"], "id": str(legacy["id"])}
    video_id = ("movie" if legacy["type"] == "movie"
                else f"episode:{legacy['season']}:{legacy['episode']}")
    return content, {"content": content, "id": video_id}


def stamp_valid(value):
    return (isinstance(value, list) and len(value) == 3
            and all(type(value[i]) is int and value[i] >= 0 for i in (0, 1))
            and isinstance(value[2], str) and re.fullmatch(r"(?:|[0-9a-f]{16})", value[2]) is not None)


def progress_valid(value):
    return (isinstance(value, dict) and set(value) == {"value", "at", "viewing", "seconds"}
            and isinstance(value["value"], (int, float)) and 0 <= value["value"] <= 1
            and stamp_valid(value["at"]) and type(value["viewing"]) is int and value["viewing"] >= 0
            and type(value["seconds"]) is int and value["seconds"] >= 0)


def video_document(video, progress, group=None):
    assert video_valid(video) and progress_valid(progress)
    result = {"format": 6, "kind": "video", "video": video,
              "register": {"progress": progress, "imported": False, "plays": {}, "cleared": None}}
    if group is not None:
        assert group_valid(group) and group["content"] == video["content"]
        result["group"] = group
    return result


def merge_reset(a, b):
    assert a is None or stamp_valid(a)
    assert b is None or stamp_valid(b)
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def content_reset_document(content, at):
    assert content_valid(content) and stamp_valid(at)
    return {"format": 6, "kind": "title", "content": content, "videosReset": at}


def group_reset_document(group, at):
    assert group_valid(group) and stamp_valid(at)
    return {"format": 6, "kind": "video-group", "group": group, "videosReset": at}


def visible_video_state(video_document_value, title_document, group_document=None):
    """Derive a video against independent covering resets, including a stale row first seen after reset."""
    assert video_document_value["kind"] == "video" and title_document["kind"] == "title"
    assert video_document_value["video"]["content"] == title_document["content"]
    reset = title_document.get("videosReset")
    if group_document is not None:
        assert video_document_value.get("group") == group_document["group"]
        reset = merge_reset(reset, group_document.get("videosReset"))
    register = video_document_value["register"]
    progress = register.get("progress")
    if reset is not None and progress is not None and progress["at"] <= reset:
        progress = None
    plays = dict(register.get("plays", {}))
    if reset is not None:
        plays = {viewing: watched_at for viewing, watched_at in plays.items() if watched_at > reset[0]}
    return {"progress": progress, "plays": plays, "watched": bool(plays)}


def operation(case):
    if case["operation"] == "save":
        assert content_valid(case["content"]) and stamp_valid(case["at"])
        return {"format": 6, "kind": "title", "content": case["content"],
                "status": {"value": "watchlist", "at": case["at"]}}
    if case["operation"] == "progress":
        return video_document(case["video"], case["progress"], case.get("group"))
    receipt = case["receipt"]
    required = {"v", "identityVersion", "household", "route", "binding", "generation", "kid", "id",
                "video", "positionSeconds", "durationSeconds", "completed", "endedAt", "expiresAt"}
    assert set(receipt) == required and receipt["v"] == 2 and receipt["identityVersion"] == 1
    assert all(re.fullmatch(r"[0-9a-f]{32}", receipt[name]) for name in ("household", "route", "binding", "kid", "id"))
    assert video_valid(receipt["video"]) and len(canonical(receipt)) <= 1792
    assert 0 <= receipt["positionSeconds"] <= receipt["durationSeconds"] and receipt["durationSeconds"] > 0
    assert receipt["expiresAt"] == receipt["endedAt"] + 604800000
    value = 1 if receipt["completed"] else receipt["positionSeconds"] / receipt["durationSeconds"]
    return {"value": value, "at": [receipt["endedAt"], 0, "a1b2c3d4e5f60718"],
            "viewing": 0, "seconds": receipt["positionSeconds"]}


def merge_progress(a, b):
    assert progress_valid(a) and progress_valid(b)
    rank = lambda p: (p["viewing"], p["value"], p["at"], p["seconds"], canonical(p))
    return max((a, b), key=rank)


def approval_key(case):
    if "content" in case:
        return key("c1:", case["content"])
    kind, ident = case["legacy"].split(":", 1)
    return key("c1:", {"namespace": "tmdb", "type": kind, "id": ident})


def tracker(case):
    primary = case.get("primary")
    if primary and primary["namespace"] in case["supported"] and primary["type"] != "live":
        return f"deliver:{primary['namespace']}:{primary['type']}:{primary['id']}"
    matches = [item for item in case["external"]
               if item["namespace"] in case["supported"] and item["type"] != "live"]
    if len(matches) != 1:
        return "skipped:unsupported_identity"
    item = matches[0]
    return f"deliver:{item['namespace']}:{item['type']}:{item['id']}"


def main():
    vectors = json.loads(VECTORS.read_text())
    assert vectors["version"] == 1
    for case in vectors["contentCases"]:
        assert content_valid(case["identity"]), case["name"]
        assert key("c1:", case["identity"]) == case["key"], case["name"]
    for case in vectors["videoCases"]:
        assert video_valid(case["identity"]), case["name"]
        assert key("v1:", case["identity"]) == case["key"], case["name"]
    for case in vectors["groupCases"]:
        assert group_valid(case["identity"]), case["name"]
        assert key("g1:", case["identity"]) == case["key"], case["name"]
    assert len({case["key"] for case in vectors["contentCases"]}) == len(vectors["contentCases"])
    for case in vectors["migrationCases"]:
        assert migrate(case["legacy"]) == (case["content"], case["video"]), case["name"]
        assert case["beforeState"] == case["afterState"], case["name"]
    for case in vectors["operationCases"]:
        actual = operation(case)
        assert actual == case.get("expected", case.get("expectedProgress")), case["name"]
    for case in vectors["mergeCases"]:
        assert merge_progress(case["a"], case["b"]) == case["expected"], case["name"]
        assert merge_progress(case["b"], case["a"]) == case["expected"], case["name"]
    for case in vectors["resetWriteCases"]:
        actual = (content_reset_document(case["content"], case["at"])
                  if case["scope"] == "content" else group_reset_document(case["group"], case["at"]))
        assert actual == case["expected"], case["name"]
    for case in vectors["resetMergeCases"]:
        assert merge_reset(case["a"], case["b"]) == case["expected"], case["name"]
        assert merge_reset(case["b"], case["a"]) == case["expected"], case["name"]
    for case in vectors["resetDerivationCases"]:
        actual = visible_video_state(case["videoDocument"], case["titleDocument"], case.get("groupDocument"))
        assert actual == case["expected"], case["name"]
    for case in vectors["trackerCases"]:
        assert tracker(case) == case["outcome"], case["name"]
    for case in vectors["maturityCases"]:
        expected = "allowed" if case["unknownRatings"] == "allow" else "blocked"
        assert case["minimumAge"] is None and case["outcome"] == expected, case["name"]
    for case in vectors["lifecycleCases"]:
        assert (case["before"] == case["after"]) == (case["action"] != "new"), case["name"]
    for case in vectors["approvalCases"]:
        assert approval_key(case) == case["expected"], case["name"]
    cutover = vectors["cutover"]
    assert cutover == {"identityVersion": 1, "wireMinimum": 6,
                       "participants": ["household", "profile:owner", "profile:kid"],
                       "states": ["preparing", "active"], "partialFailure": "roll_forward",
                       "oldClient": {"status": 426, "error": "upgrade_required", "min": 6},
                       "dualWrite": False}
    print("content-identity-v1: records, merge, migration, tracker, approvals and cutover valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
