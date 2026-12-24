#!/usr/bin/env python3
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/source-presentation-v1.json"
SAFE = 9_007_199_254_740_991
LOCALE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$")
READINESS = {"ready", "preparing", "unavailable", "unknown"}
ALLOWED = {"ready": {"play"}, "preparing": set(), "unavailable": {"prepare"}, "unknown": set()}
AVAILABILITY = {"instant", "strong", "fair", "weak", "unavailable"}
PREPARABLE = {"strong", "fair", "weak", "unavailable"}


def fail():
    raise ValueError("invalid_source_presentation")


def text(value):
    return isinstance(value, str) and bool(value) and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)


def presentation(stream):
    name = stream.get("name")
    description = stream.get("description")
    if name is not None or description is not None:
        if name is not None and not text(name): fail()
        if description is not None and not text(description): fail()
        return {k: v for k, v in (("name", name), ("description", description)) if v is not None}
    title = stream.get("title")
    return {"legacyTitle": title} if text(title) else {}


def validate_media(media):
    if not isinstance(media, dict) or not set(media) <= {"container", "videoCodec", "audioCodecs", "frameRate", "languages", "sizeBytes"}: fail()
    for key in ("container", "videoCodec"):
        if key in media and not text(media[key]): fail()
    for key in ("audioCodecs", "languages"):
        if key in media and (not isinstance(media[key], list) or not media[key] or not all(text(v) for v in media[key])): fail()
    if "languages" in media and not all(LOCALE.fullmatch(v) for v in media["languages"]): fail()
    if "sizeBytes" in media and (type(media["sizeBytes"]) is not int or not 0 <= media["sizeBytes"] <= SAFE): fail()
    if "frameRate" in media:
        rate = media["frameRate"]
        if not isinstance(rate, dict) or set(rate) != {"numerator", "denominator"}: fail()
        if any(type(rate[k]) is not int or not 1 <= rate[k] <= SAFE for k in rate): fail()


def validate_availability(readiness, actions, availability):
    if (readiness == "ready") != (availability == "instant"): fail()
    if readiness == "unavailable" and "prepare" not in actions and availability != "unavailable": fail()
    if (readiness == "preparing" or "prepare" in actions) and availability not in PREPARABLE: fail()


def normalize(stream):
    if not isinstance(stream, dict): fail()
    standard_stream = {key: value for key, value in stream.items() if key != "denSource"}
    result = {"readiness": "unknown", "actions": [], "display": presentation(stream), "stream": standard_stream}
    if "denSource" not in stream:
        return result
    extension = stream["denSource"]
    if not isinstance(extension, dict) or not {"sourceOptionId", "actions"} <= set(extension) <= {"sourceOptionId", "readiness", "availability", "actions", "media"}: fail()
    if not text(extension["sourceOptionId"]): fail()
    readiness = extension.get("readiness", "unknown")
    actions = extension["actions"]
    if readiness not in READINESS or not isinstance(actions, list) or not all(isinstance(action, str) for action in actions): fail()
    if len(actions) != len(set(actions)): fail()
    if not set(actions) <= ALLOWED[readiness]: fail()
    if "availability" in extension and not text(extension["availability"]): fail()
    # A tier this version does not know is read as no tier, so later versions can add one without a bump.
    availability = extension.get("availability") if extension.get("availability") in AVAILABILITY else None
    if availability is not None:
        validate_availability(readiness, actions, availability)
        result["availability"] = availability
    if "media" in extension:
        validate_media(extension["media"])
        result["media"] = extension["media"]
    result.update({"readiness": readiness, "actions": actions})
    return result


def behavior(stream):
    extension = stream["denSource"]
    return {k: extension[k] for k in ("sourceOptionId", "readiness", "availability", "actions", "media") if k in extension}


def main():
    vectors = json.loads(VECTORS.read_text())
    assert vectors["version"] == 1
    minimum = vectors["minimumClientVersion"]
    for case in vectors["cases"]:
        request, response = case["request"], case["response"]
        advert = response["denSourcePresentation"]
        assert LOCALE.fullmatch(request["interfaceLocale"]), case["name"]
        assert advert == {"version": 1, "minimumClientVersion": minimum, "interfaceLocale": request["interfaceLocale"]}, case["name"]
        assert request["clientVersion"] >= minimum, case["name"]
        assert [normalize(stream) for stream in response["streams"]] == case["expected"], case["name"]
    assert normalize({"denSource": vectors["unreportedReadiness"]}) == {"readiness": "unknown", "actions": [], "display": {}, "stream": {}}
    for extension in vectors["inconsistentAvailability"]:
        try:
            normalize({"denSource": extension})
        except ValueError:
            continue
        raise AssertionError(f"inconsistent availability accepted: {extension['sourceOptionId']}")
    legacy = vectors["legacyTitle"]
    assert presentation(legacy["stream"]) == legacy["display"]
    pair = vectors["presentationOnly"]
    assert behavior(pair["base"]) == behavior(pair["changed"])
    assert vectors["upgradeRequired"] == {"requestClientVersion": minimum - 1, "error": {"error": "client_update_required", "version": 1, "minimumClientVersion": minimum}}
    stream_count = sum(len(case["response"]["streams"]) for case in vectors["cases"])
    print(f"source-presentation-v1: {len(vectors['cases'])} response cases, {stream_count} streams, legacy and upgrade fallbacks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
