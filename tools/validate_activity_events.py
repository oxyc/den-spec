#!/usr/bin/env python3
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/activity-events-v1.json"
PLAYER_ACTION = {"playing": "start", "paused": "pause", "stopped": "stop"}
LIBRARY_ACTION = {"watched": "watched", "unwatched": "unwatched",
                  "save": "libraryAdd", "remove": "libraryRemove"}


def project(event, identity, video, locator):
    assert video["content"] == identity
    kind = event["kind"]
    if kind in {"play", "progress"}:
        action = "start" if kind == "play" else PLAYER_ACTION[event["state"]]
        return {"resource": "player", "type": locator["type"], "id": locator["videoId"],
                "extra": {"action": action, "currentTime": str(event["positionMillis"]),
                          "duration": str(event["durationMillis"])}}
    extra = {"action": LIBRARY_ACTION[kind]}
    if kind in {"watched", "unwatched"} and not event.get("contentOnly"):
        extra["videoId"] = locator["videoId"]
    return {"resource": "library", "type": locator["type"], "id": locator["contentId"],
            "extra": extra}


def replay(case):
    profile = case.get("profileId", "owner")
    addon = case.get("addon", "addon:11111111111111111111111111111111")
    seen, queue = set(), []
    for event in case["events"]:
        key = (event["profileId"], event["addon"], event["eventId"])
        eligible = (event.get("origin", True) and event.get("policyAllowed", True)
                    and event["profileId"] == profile and event["addon"] == addon
                    and event["profileId"] != "visitor" and event["occurredAt"] >= case["enabledAt"]
                    and event["consentGeneration"] == 3)
        if eligible and key not in seen:
            seen.add(key)
            queue.append(event)
    calls, settled, index = [], [], 0
    for result in case["results"]:
        if not queue:
            break
        if result == "offline":
            continue
        calls.append(queue[0]["eventId"])
        index += 1
        assert index <= 6
        if result == "ok" or result == "terminal":
            settled.append(queue.pop(0)["eventId"])
            index = 0
    return calls, settled


def cutover(request, vectors):
    return 200 if (request["contractVersion"] == 1
                   and request["libraryWire"] >= vectors["minimumLibraryWire"]
                   and request["clientVersion"] >= vectors["minimumClientVersions"][request["product"]]) else 426


def main():
    vectors = json.loads(VECTORS.read_text())
    assert vectors["version"] == 1 and vectors["minimumLibraryWire"] == 6
    assert vectors["video"]["content"] == vectors["identity"]
    assert len(vectors["retry"]["delaysMillis"]) == 6
    for case in vectors["mappingCases"]:
        if "events" in case:
            actual = [project(event, vectors["identity"], vectors["video"], vectors["locator"])
                      for event in case["events"]]
        else:
            actual = project(case["event"], vectors["identity"], vectors["video"], vectors["locator"])
        assert actual == case["expected"], case["name"]
    for case in vectors["queueCases"]:
        calls, settled = replay(case)
        assert calls == case["expectedCalls"], case["name"]
        if "expectedSettled" in case:
            assert settled == case["expectedSettled"], case["name"]
    for case in vectors["cutoverCases"]:
        assert cutover(case["request"], vectors) == case["expected"]
    print(f"activity-events-v1: {len(vectors['mappingCases'])} mappings, "
          f"{len(vectors['queueCases'])} queue cases, {len(vectors['cutoverCases'])} cutover cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
