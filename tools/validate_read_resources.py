#!/usr/bin/env python3
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/read-resources-v1.json"
STATES = {"declared", "recognized", "executable", "tested"}


def identity(authority, item):
    return {"namespace": authority, "type": item["type"], "id": item["id"]}


def video_identity(content, video_id):
    return {"content": content, "id": video_id}


def project_manifest(case, support):
    manifest, authority = case["input"], case["authority"]
    resources = []
    for value in manifest["resources"]:
        if isinstance(value, str):
            name, types, prefixes = value, manifest["types"], manifest.get("idPrefixes", [])
        else:
            name, types, prefixes = value["name"], value["types"], value.get("idPrefixes", [])
        resources.append({"name": name, "types": types, "idPrefixes": prefixes, "support": support[name]})
    fields = []
    for value in manifest.get("config", []):
        field = {"key": value["key"], "kind": value["type"], "label": value.get("title", value["key"]), "required": value.get("required", False)}
        if "default" in value: field["default"] = value["default"]
        if "options" in value: field["choices"] = value["options"]
        fields.append(field)
    catalogs = []
    for value in manifest["catalogs"]:
        extras = []
        for raw in value.get("extra", []):
            extra = {"name": raw["name"], "required": raw.get("isRequired", False)}
            if "options" in raw: extra["choices"] = raw["options"]
            if "optionsLimit" in raw: extra["maximumSelections"] = raw["optionsLimit"]
            extras.append(extra)
        catalogs.append({"type": value["type"], "id": value["id"], "name": value["name"], "extras": extras})
    hints = manifest.get("behaviorHints", {})
    return {"authority": authority, "manifestId": manifest["id"], "manifestVersion": manifest["version"], "name": manifest["name"], "description": manifest["description"], "configuration": {"configurable": hints.get("configurable", False), "required": hints.get("configurationRequired", False), "configured": case["configured"], "fields": fields}, "resources": resources, "catalogs": catalogs}


def project_item(authority, raw, detailed=False):
    content = identity(authority, raw)
    result = {"identity": content, "name": raw["name"], "external": [], "minimumAge": None}
    artwork_map = {"poster":"poster", "background":"background", "logo":"logo", "banner":"banner", "posterShape":"shape"}
    artwork = {target: raw[source] for source, target in artwork_map.items() if source in raw}
    if artwork: result["artwork"] = artwork
    fact_map = {"description":"description", "releaseInfo":"releaseInfo", "released":"released", "runtime":"runtime", "genres":"genres", "language":"language", "country":"country", "imdbRating":"rating", "director":"directors", "cast":"cast", "writer":"writers", "awards":"awards"}
    facts = {target: raw[source] for source, target in fact_map.items() if source in raw}
    if facts: result["facts"] = facts
    if detailed and raw.get("links"):
        result["links"] = [{"label": link["name"], "category": link["category"], "action": {"kind":"external", "url":link["url"]}} for link in raw["links"]]
    if detailed and raw.get("behaviorHints", {}).get("defaultVideoId"):
        result["behavior"] = {"defaultVideo": video_identity(content, raw["behaviorHints"]["defaultVideoId"])}
    if detailed and "videos" in raw:
        keep = ("title", "released", "season", "episode", "thumbnail", "overview", "available", "startTime", "endTime", "runtime", "genres", "cast", "directors", "links", "ratings")
        result["videos"] = [dict({"identity": video_identity(content, video["id"])}, **{key: video[key] for key in keep if key in video}) for video in raw["videos"]]
    return result


def project_sources(raw_streams, assigned):
    sources, external = [], []
    for index, stream in enumerate(raw_streams):
        if "externalUrl" in stream:
            external.append({"kind":"external", "label":stream.get("name") or stream.get("description") or stream.get("title") or "Open", "url":stream["externalUrl"]})
            continue
        source = {"sourceOptionId": assigned[index], "readiness":"ready", "actions":["play"]}
        for key in ("name", "description"):
            if key in stream: source[key] = stream[key]
        if "denSource" in stream and "media" in stream["denSource"]: source["media"] = stream["denSource"]["media"]
        hints = stream.get("behaviorHints", {})
        if "videoSize" in hints: source["media"] = {**source.get("media", {}), "sizeBytes":hints["videoSize"]}
        if "countryWhitelist" in hints: source["countryRestrictions"] = {"allow":hints["countryWhitelist"]}
        if "subtitles" in stream:
            source["subtitles"] = [project_track(track) for track in stream["subtitles"]]
        if "bingeGroup" in hints: source["behavior"] = {"bingeGroup":hints["bingeGroup"]}
        sources.append(source)
    return {"sources": sources, "externalActions": external}


def project_track(track):
    result = {"id":track["id"], "language":track["lang"]}
    if "label" in track: result["label"] = track["label"]
    result["delivery"] = {"url":track["url"]}
    return result


def main():
    vectors = json.loads(VECTORS.read_text())
    assert vectors["version"] == 1 and vectors["minimumLibraryWire"] == 6
    context = vectors["projectionContext"]
    assert set(context) == {"interfaceLocale", "profileId", "contentPolicy"}
    assert set(context["contentPolicy"]) == {"maximumAge", "unknownRatings", "revision"}
    assert project_manifest(vectors["manifestCase"], vectors["support"]) == vectors["manifestCase"]["expected"]
    declared = [resource for resource in vectors["manifestCase"]["expected"]["resources"] if resource["support"] == "declared"]
    assert declared and all(resource["name"] == "calendar-sync" for resource in declared)

    evidence = {"manifestCase"}
    for case in vectors["exchanges"]:
        evidence.add(case["name"])
        if case["kind"] == "catalog":
            assert "country" in case["request"]["arguments"]
            actual = {"items":[project_item(vectors["manifestCase"]["authority"], item) for item in case["input"]["metas"]]}
        elif case["kind"] == "metadata":
            actual = project_item(vectors["manifestCase"]["authority"], case["input"]["meta"], True)
        elif case["kind"] == "sources":
            actual = project_sources(case["input"]["streams"], case["assignedSourceOptionIds"])
            assert all("externalUrl" not in source for source in actual["sources"])
        elif case["kind"] == "subtitles":
            actual = {"tracks":[project_track(track) for track in case["input"]["subtitles"]]}
        else:
            raise AssertionError(case["kind"])
        assert actual == case["expected"], case["name"]

    collision = vectors["collisionCase"]
    actual = [{"namespace": authority, **collision["local"]} for authority in collision["authorities"]]
    assert actual == collision["expected"] and len({json.dumps(value, sort_keys=True) for value in actual}) == 2
    for row in vectors["compatibilityMatrix"]:
        assert row["status"] in STATES and set(row["evidence"]) <= evidence
        if row["status"] == "tested": assert row["evidence"]
    minimum = vectors["minimumClientVersion"]
    assert vectors["upgradeRequired"] == {"clientVersion":minimum - 1, "error":{"error":"update_required", "v":1, "readResources":1, "minimumClientVersion":minimum, "minimumLibraryWire":6}}
    print(f"read-resources-v1: {len(vectors['exchanges'])} exchanges, {len(vectors['compatibilityMatrix'])} compatibility rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
