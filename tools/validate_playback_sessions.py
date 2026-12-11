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
    "sourceOptionId", "preparationHandle", "jobId", "sessionId", "continuityId", "receiptId", "requestId"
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
    assert case["target"] in {"preparation", "session"}
    grants = set(case["grants"])
    actions = {"close"}
    if case["target"] == "session" and failure["scope"] == "source":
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
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def validate_delivery(delivery):
    assert isinstance(delivery, dict)
    if delivery.get("kind") == "embedded":
        assert delivery == {"kind": "embedded"}
    else:
        assert set(delivery) == {"expiresAt", "format", "kind", "url"}
        assert delivery["kind"] == "sidecar"
        assert isinstance(delivery["format"], str) and delivery["format"]
        assert type(delivery["expiresAt"]) is int and delivery["expiresAt"] > 0
        assert delivery["url"].startswith("https://")


def validate_tracks_shape(tracks):
    assert isinstance(tracks, dict) and set(tracks) == {"audio", "selection", "subtitles"}
    assert isinstance(tracks["audio"], list) and isinstance(tracks["subtitles"], list)

    audio_handles = set()
    for track in tracks["audio"]:
        assert set(track) == {"handle", "label", "language"}
        assert all(isinstance(track[key], str) and track[key] for key in track)
        assert track["handle"] not in audio_handles
        audio_handles.add(track["handle"])

    subtitle_handles = set()
    for track in tracks["subtitles"]:
        assert set(track) == {"delivery", "handle", "label", "language"}
        assert all(isinstance(track[key], str) and track[key] for key in ("handle", "label", "language"))
        assert track["handle"] not in subtitle_handles
        subtitle_handles.add(track["handle"])
        validate_delivery(track["delivery"])

    selection = tracks["selection"]
    assert isinstance(selection, dict) and set(selection) == {"audio", "subtitle"}
    for kind, handles, special in (
        ("audio", audio_handles, {"automatic"}),
        ("subtitle", subtitle_handles, {"automatic", "off"}),
    ):
        choice = selection[kind]
        assert set(choice) == {"active", "fallback", "requested"}
        assert choice["active"] is None or choice["active"] in handles
        assert isinstance(choice["requested"], str) and choice["requested"]
        assert type(choice["fallback"]) is bool
        if choice["requested"] in special:
            assert choice["fallback"] is False
            if choice["requested"] == "off":
                assert choice["active"] is None
        else:
            assert choice["fallback"] is (choice["active"] != choice["requested"])


def check_transition(case):
    before, after, expected = case["before"], case["after"], case["expected"]
    if "tracks" in before:
        validate_tracks_shape(before["tracks"])
    if "tracks" in after:
        validate_tracks_shape(after["tracks"])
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
            assert set(case["request"]["selection"]) == {"mode", "sourceOptionId"}
            assert case["request"]["selection"]["mode"] == "explicit"
            assert expected["created"] == ["preparation", "job"]
        elif kind == "prepare_replay":
            original = named[case["original"]]
            assert case["request"] == original["request"]
            assert expected["created"] == []
            for field in ("preparationHandle", "jobId", "attempt"):
                assert expected[field] == original["expected"][field]
        elif kind == "preparation_retry_too_early":
            assert case["request"]["at"] < case["before"]["retryAt"]
            assert expected["attempt"] == case["before"]["attempt"]
            assert expected["created"] == []
        elif kind == "preparation_retry":
            assert case["request"]["at"] >= case["before"]["retryAt"]
            assert expected["attempt"] == case["before"]["attempt"] + 1
            assert expected["created"] == []
            for field in ("preparationHandle", "jobId"):
                assert expected[field] == case["before"][field]
        elif kind == "preparation_retry_replay":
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
        elif kind == "session_retry":
            before = case["before"]
            assert before["availability"] == "failed"
            assert before["failure"]["scope"] in {"source", "session", "service"}
            assert case["now"] >= before["failure"]["retryAt"]
            assert "retry" in before["allowedActions"]
            assert set(case["request"]) == {"interfaceLocale", "requestId", "v"}
            assert expected["attempt"] == before["attempt"] + 1
            assert expected["created"] == []
            validate_tracks_shape(before["tracks"])
            validate_tracks_shape(expected["tracks"])
            for field in ("preparationHandle", "jobId", "sessionId", "continuityId", "receiptId", "tracks"):
                assert expected[field] == before[field]
        elif kind == "session_retry_replay":
            original = named[case["original"]]
            assert case["request"] == original["request"]
            assert expected["attempt"] == case["before"]["attempt"]
            assert expected["created"] == []
            validate_tracks_shape(expected["tracks"])
            for field in ("preparationHandle", "jobId", "sessionId", "continuityId", "receiptId", "tracks"):
                assert expected[field] == case["before"][field]
        elif kind in {"renew", "replace", "next_episode"}:
            check_transition(case)
            if kind == "replace":
                selection = case["request"]["selection"]
                assert set(selection) == {"mode", "sourceOptionId"} and selection["mode"] == "explicit"
                subtitle = case["after"]["tracks"]["selection"]["subtitle"]
                assert subtitle["requested"] == "sub-es"
                assert subtitle["fallback"] is True
        elif kind == "close_preparation_shared":
            prep_owner = f"preparation:{case['before']['preparationHandle']}"
            assert set(expected["owners"]) == set(case["before"]["owners"]) - {prep_owner}
            assert any(owner.startswith("session:") for owner in expected["owners"])
            assert expected["closed"] is True and expected["created"] == []
        elif kind == "close_preparation_replay":
            original = named[case["original"]]
            assert case["request"] == original["request"]
            assert expected == original["expected"]
        elif kind == "close_session_shared":
            session_owner = f"session:{case['before']['sessionId']}"
            assert set(expected["owners"]) == set(case["before"]["owners"]) - {session_owner}
            assert any(owner.startswith("preparation:") for owner in expected["owners"])
            assert expected["closed"] is True and expected["created"] == []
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
        assert set(track) == {"delivery", "handle", "label", "language"}
        assert expected["controlIdentity"] == track["handle"]
        assert expected["displayText"] == track["label"]
        assert expected["urlIsIdentity"] is False
        validate_delivery(track["delivery"])
        by_handle.setdefault(track["handle"], set()).add(track["label"])
    assert any(len(labels) > 1 for labels in by_handle.values()), "fixtures must vary localized display text"


RECEIVERS = {"airplay", "cast"}
KEEPS_RECEIVER = {"renew", "retry", "select_tracks"}


def receiver_member(request):
    """`player` as session intent: a known receiver, or None for an absent or ignored value."""
    value = request.get("player")
    return value if value in RECEIVERS else None


def receiver_after(current, step):
    operation, request = step["operation"], step["request"]
    if operation == "start":
        return receiver_member(request)
    if operation in KEEPS_RECEIVER:
        assert "player" not in request, f"{operation} carries no receiver intent"
        return current
    if operation == "replace":
        assert step["outcome"] in {"committed", "failed"}
        if step["outcome"] == "failed":
            return current
        return receiver_member(request) or current
    raise AssertionError(f"unknown receiver intent operation: {operation}")


def validate_receiver_intent(cases):
    names = [case["name"] for case in cases]
    assert len(set(names)) == len(names), "receiver intent case names must be unique"
    seen = {"airplay": False, "cast": False, "ignored": False, "failed": False, "adopted": False}
    for case in cases:
        current = None
        for step in case["steps"]:
            request, expected = step["request"], step["expected"]
            assert request["v"] == 1 and request["requestId"] and request["interfaceLocale"]
            if step["operation"] == "start":
                if "preparationHandle" in request:
                    assert "contentRef" not in request and "selection" not in request
                    assert expected["deliveryPreparedAgain"] is False, case["name"]
                    seen["adopted"] = True
                else:
                    assert request["contentRef"] and request["selection"]["mode"] in {"automatic", "explicit"}
            if "player" in request and request["player"] not in RECEIVERS:
                seen["ignored"] = True
            if step.get("outcome") == "failed":
                seen["failed"] = True
            current = receiver_after(current, step)
            assert expected["receiver"] == current, f"{case['name']}: {step['operation']}"
            if current:
                seen[current] = True
    assert all(seen.values()), f"receiver intent fixtures must cover {sorted(k for k, v in seen.items() if not v)}"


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
    validate_receiver_intent(vectors["receiverIntentCases"])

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
        f"{len(vectors['trackCases'])} track, "
        f"{len(vectors['receiverIntentCases'])} receiver intent cases"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
