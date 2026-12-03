#!/usr/bin/env python3
"""Validate the neutral playback-sessions-v1 fixtures and their state invariants."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors" / "playback-sessions-v1.json"
CONTROL_GRANTS = {"close", "renew", "replace", "retry", "select_tracks"}
STATE_ACTIONS = CONTROL_GRANTS
REQUIRED_GRANT = {
    "prepare": "prepare",
    "start": "start",
    "retry": "retry",
    "renew": "renew",
    "replace": "replace",
    "select_tracks": "select_tracks",
    "close": "close",
}
IDENTITY_FIELDS = {
    "sourceId", "preparationHandle", "jobId", "sessionId", "continuityId", "receiptId", "requestId"
}


def capability_decision(case):
    if case["contractVersion"] != 1:
        error = "playback_sessions_unsupported"
    elif case["clientVersion"] < case["minimumClientVersion"]:
        error = "minimum_client_version"
    else:
        return {"decision": "allow"}
    locale = case["interfaceLocale"]
    return {
        "action": "reload" if case["client"] == "web" else "update_required",
        "decision": "refuse",
        "displayText": case["displayText"][locale],
        "error": error,
        "minimumClientVersion": case["minimumClientVersion"],
        "playbackSessions": 1,
        "v": 1,
    }


def authorization_decision(case):
    grants = set(case["grants"])
    operation = case["operation"]
    allowed = REQUIRED_GRANT[operation] in grants
    delivery = case.get("delivery")
    if operation in {"start", "replace"}:
        allowed = allowed and f"deliver_{delivery}" in grants
    if not allowed:
        return {"decision": "refuse", "error": "not_allowed"}
    state_actions = set(case.get("stateActions", STATE_ACTIONS))
    return {
        "decision": "allow",
        "allowedActions": sorted(grants & state_actions & CONTROL_GRANTS),
    }


def failure_decision(case):
    failure = case["failure"]
    assert case["interfaceLocale"] and failure["displayText"]
    grants = set(case["grants"])
    actions = {"close"}
    if failure["scope"] == "source":
        actions.add("replace")
    retry_at = failure.get("retryAt")
    if retry_at is not None and case["now"] >= retry_at:
        actions.add("retry")
    return {
        "allowedActions": sorted(actions & grants),
        "retryAllowedAt": retry_at,
        "structuredProvider": False,
    }


def at_path(value, path):
    for part in path.split("."):
        value = value[part]
    return value


def check_transition(case):
    before, after, expected = case["before"], case["after"], case["expected"]
    for path in expected["stable"]:
        assert at_path(before, path) == at_path(after, path), f"{case['name']}: {path} changed"
    for path in expected["changed"]:
        assert at_path(before, path) != at_path(after, path), f"{case['name']}: {path} did not change"


def walk_identities(value, found):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in IDENTITY_FIELDS and isinstance(child, str):
                found.setdefault(child, set()).add(key)
            walk_identities(child, found)
    elif isinstance(value, list):
        for child in value:
            walk_identities(child, found)


def validate_operations(cases):
    named = {case["name"]: case for case in cases}
    assert len(named) == len(cases), "operation case names must be unique"
    for case in cases:
        kind = case["kind"]
        expected = case["expected"]
        if kind == "prepare":
            assert case["request"]["selection"]["mode"] == "explicit"
            assert expected["created"] == ["preparation", "job"]
        elif kind == "prepare_replay":
            original = named[case["original"]]
            assert case["request"] == original["request"]
            assert expected["created"] == []
            for field in ("preparationHandle", "jobId", "attempt"):
                assert expected[field] == original["expected"][field]
        elif kind == "retry_too_early":
            assert case["request"]["at"] < case["before"]["retryAt"]
            assert expected["attempt"] == case["before"]["attempt"]
            assert expected["created"] == []
        elif kind == "retry":
            assert case["request"]["at"] >= case["before"]["retryAt"]
            assert expected["attempt"] == case["before"]["attempt"] + 1
            assert expected["created"] == []
            for field in ("preparationHandle", "jobId"):
                assert expected[field] == case["before"][field]
        elif kind == "retry_replay":
            original = named[case["original"]]
            assert case["request"] == original["request"]
            assert expected["attempt"] == case["before"]["attempt"]
            assert expected["created"] == []
        elif kind == "start_from_preparation":
            assert "selection" not in case["request"] and "contentRef" not in case["request"]
            for field in ("preparationHandle", "jobId"):
                assert expected[field] == case["before"][field]
            assert expected["created"] == ["session", "receipt"]
            assert set(expected["owners"]) == set(case["before"]["owners"]) | {"session:session-1"}
        elif kind == "immediate_start":
            assert case["request"]["selection"] == {"mode": "automatic"}
            assert expected["created"] == ["preparation", "job", "session", "receipt"]
            assert expected["owners"] == [f"session:{expected['sessionId']}"]
        elif kind == "start_replay":
            original = named[case["original"]]
            assert case["request"] == original["request"]
            assert expected["created"] == []
            for field in ("preparationHandle", "jobId", "sessionId", "continuityId", "receiptId"):
                assert expected[field] == original["expected"][field]
        elif kind in {"renew", "replace", "next_episode"}:
            check_transition(case)
            if kind == "replace":
                assert case["request"]["selection"]["mode"] == "explicit"
                assert case["after"]["tracks"]["subtitle"]["requested"] == "sub-es"
                assert case["after"]["tracks"]["subtitle"]["fallback"] is True
        elif kind == "close":
            assert expected["owners"] == [] and expected["closed"] is True
        elif kind == "close_replay":
            original = named[case["original"]]
            assert case["request"] == original["request"]
            assert expected == original["expected"]
        else:
            raise AssertionError(f"unknown operation case kind: {kind}")


def validate_tracks(cases):
    by_handle = {}
    for case in cases:
        track, expected = case["track"], case["expected"]
        assert expected["controlIdentity"] == track["handle"]
        assert expected["displayText"] == track["label"]
        assert expected["urlIsIdentity"] is False
        delivery = track["delivery"]
        if delivery["kind"] == "sidecar":
            assert delivery["url"].startswith("https://") and delivery["expiresAt"] > 0
        else:
            assert delivery == {"kind": "embedded"}
        by_handle.setdefault(track["handle"], set()).add(track["label"])
    assert any(len(labels) > 1 for labels in by_handle.values()), "fixtures must vary localized display text"


def main():
    vectors = json.loads(VECTORS.read_text())
    assert vectors["version"] == 1
    for case in vectors["cutoverCases"]:
        assert capability_decision(case) == case["expected"], case["name"]
    for case in vectors["authorizationCases"]:
        assert authorization_decision(case) == case["expected"], case["name"]
    for case in vectors["failureCases"]:
        assert failure_decision(case) == case["expected"], case["name"]
    validate_operations(vectors["operationCases"])
    validate_tracks(vectors["trackCases"])

    identities = {}
    walk_identities(vectors, identities)
    collisions = {value: fields for value, fields in identities.items() if len(fields) > 1}
    assert not collisions, f"identity kinds share values: {collisions}"

    print(
        "playback-sessions-v1: "
        f"{len(vectors['cutoverCases'])} cutover, "
        f"{len(vectors['authorizationCases'])} authorization, "
        f"{len(vectors['failureCases'])} failure, "
        f"{len(vectors['operationCases'])} operation, "
        f"{len(vectors['trackCases'])} track cases"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
