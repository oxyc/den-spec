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


def migrate(legacy):
    content = {"namespace": "tmdb", "type": legacy["type"], "id": str(legacy["id"])}
    video_id = ("movie" if legacy["type"] == "movie"
                else f"episode:{legacy['season']}:{legacy['episode']}")
    return content, {"content": content, "id": video_id}


def tracker(case):
    candidates = ([case["primary"]] if "primary" in case else []) + case["external"]
    matches = [item for item in candidates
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
    assert len({case["key"] for case in vectors["contentCases"]}) == len(vectors["contentCases"])
    for case in vectors["migrationCases"]:
        assert migrate(case["legacy"]) == (case["content"], case["video"]), case["name"]
        assert case["beforeState"] == case["afterState"], case["name"]
    assert all(case["outcome"] == "stored" for case in vectors["operationCases"])
    for case in vectors["trackerCases"]:
        assert tracker(case) == case["outcome"], case["name"]
    for case in vectors["maturityCases"]:
        expected = "allowed" if case["unknownRatings"] == "allow" else "blocked"
        assert case["minimumAge"] is None and case["outcome"] == expected, case["name"]
    for case in vectors["lifecycleCases"]:
        assert (case["before"] == case["after"]) == (case["action"] != "new"), case["name"]
    assert vectors["cutover"] == {"identityVersion": 1, "wireMinimum": 6,
                                  "oldClient": {"status": 426, "error": "content_identity_v1_required",
                                                "minimum": 6}, "dualWrite": False}
    print("content-identity-v1: identity, migration, tracker, maturity, lifecycle and cutover fixtures valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
