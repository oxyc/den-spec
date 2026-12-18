#!/usr/bin/env python3
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/read-resources-v1.json"
STATES = {"declared", "recognized", "executable", "tested"}
MEDIA_LOCATORS = ("url", "ytId", "infoHash", "nzbUrl", "rarUrls", "zipUrls",
                  "7zipUrls", "tgzUrls", "tarUrls")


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
        resources.append({"name": name, "types": types, "idPrefixes": prefixes,
                          "support": support.get(name, "declared")})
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


def link_action(authority, link):
    parsed = urlparse(link["url"])
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parsed.scheme == "stremio" and len(parts) == 4 and parts[0] == "discover":
        arguments = {key: values[0] if len(values) == 1 else values
                     for key, values in parse_qs(parsed.query, keep_blank_values=True).items()}
        return {"kind": "catalog", "authority": authority, "type": parts[2],
                "catalogId": parts[3], "arguments": arguments}
    if parsed.scheme == "stremio" and len(parts) in {3, 4} and parts[0] == "detail":
        content = {"namespace": authority, "type": parts[1], "id": parts[2]}
        action = {"kind": "content", "identity": content}
        if len(parts) == 4:
            action["video"] = video_identity(content, parts[3])
        return action
    if parsed.scheme == "https":
        return {"kind": "external", "url": link["url"]}
    return {"kind": "unsupported"}


def project_item(authority, raw, detailed=False, assigned_inline=None, context=None):
    if context:
        raw = {**raw, **raw.get("localized", {}).get(context["interfaceLocale"], {})}
    content = identity(authority, raw)
    result = {"identity": content, "name": raw["name"], "external": [],
              "minimumAge": raw.get("minimumAge")}
    artwork_map = {"poster":"poster", "background":"background", "logo":"logo", "banner":"banner", "posterShape":"shape"}
    artwork = {target: raw[source] for source, target in artwork_map.items() if source in raw}
    if artwork: result["artwork"] = artwork
    fact_map = {"description":"description", "releaseInfo":"releaseInfo", "released":"released", "runtime":"runtime", "genres":"genres", "language":"language", "country":"country", "imdbRating":"rating", "director":"directors", "cast":"cast", "writer":"writers", "awards":"awards"}
    facts = {target: raw[source] for source, target in fact_map.items() if source in raw}
    if facts: result["facts"] = facts
    if detailed:
        links = []
        if raw.get("website"):
            links.append({"label": "Website", "category": "website",
                          "action": {"kind": "external", "url": raw["website"]}})
        links.extend({"label": link["name"], "category": link["category"],
                      "action": link_action(authority, link)} for link in raw.get("links", []))
        if links:
            result["links"] = links
        if raw.get("trailers"):
            result["trailers"] = [{key: trailer[key] for key in ("source", "type") if key in trailer}
                                  for trailer in raw["trailers"]]
    hints = raw.get("behaviorHints", {})
    behavior = {}
    if detailed and hints.get("defaultVideoId"):
        behavior["defaultVideo"] = video_identity(content, hints["defaultVideoId"])
    for key in ("isLive", "hasScheduledVideos"):
        if detailed and key in hints:
            behavior[key] = hints[key]
    if behavior:
        result["behavior"] = behavior
    if detailed and "videos" in raw:
        keep = ("title", "released", "season", "episode", "thumbnail", "overview", "available", "startTime", "endTime", "runtime", "genres", "cast", "directors", "links", "ratings")
        videos = []
        assigned_inline = assigned_inline or {}
        for video in raw["videos"]:
            projected = dict({"identity": video_identity(content, video["id"])},
                             **{key: video[key] for key in keep if key in video})
            video_behavior = {key: video[key] for key in ("isLive", "hasScheduledVideos") if key in video}
            video_behavior.update({key: video.get("behaviorHints", {})[key]
                                   for key in ("isLive", "hasScheduledVideos")
                                   if key in video.get("behaviorHints", {})})
            if video_behavior:
                projected["behavior"] = video_behavior
            if "streams" in video:
                projected.update(project_sources(authority, video["streams"],
                                                 assigned_inline.get(video["id"], [])))
            videos.append(projected)
        result["videos"] = videos
    return result


def project_sources(authority, raw_streams, assigned):
    sources, external = [], []
    for index, stream in enumerate(raw_streams):
        if "externalUrl" in stream:
            action = link_action(authority, {"url": stream["externalUrl"]})
            external.append({"label": stream.get("name") or stream.get("description")
                             or stream.get("title") or "Open", **action})
            continue
        extension = stream.get("denSource")
        if extension is None:
            assert index < len(assigned) and assigned[index]
            invocable = any(key in stream for key in MEDIA_LOCATORS)
            source = {"sourceOptionId": assigned[index],
                      "readiness": "ready" if invocable else "unknown",
                      "actions": ["play"] if invocable else []}
        else:
            source = {"sourceOptionId": extension["sourceOptionId"],
                      "readiness": extension.get("readiness", "unknown"),
                      "actions": extension["actions"]}
        for key in ("name", "description"):
            if key in stream: source[key] = stream[key]
        if "name" not in stream and "description" not in stream and "title" in stream:
            source["legacyTitle"] = stream["title"]
        if extension and "availability" in extension: source["availability"] = extension["availability"]
        if extension and "media" in extension: source["media"] = extension["media"]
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


def request_forwarding(kind, request):
    assert isinstance(request.get("authority"), str) and request["authority"].startswith("addon:")
    assert isinstance(request.get("arguments"), dict)
    assert all(isinstance(value, str) or
               (isinstance(value, list) and all(isinstance(item, str) for item in value))
               for value in request["arguments"].values())
    if kind == "catalog":
        assert set(request) == {"authority", "catalogId", "type", "arguments"}
    else:
        required = {"authority", "content", "locator", "arguments"}
        if kind in {"sources", "subtitles"}:
            required.add("video")
        assert set(request) == required
        assert request["content"]["namespace"] == request["authority"]
        assert request["locator"]["addon"] == request["authority"]
        if "video" in request:
            assert request["video"]["content"] == request["content"]
    return json.loads(json.dumps(request))


def policy_allows(item, policy):
    age = item.get("minimumAge")
    if age is None:
        return policy["unknownRatings"] == "allow"
    maximum = policy["maximumAge"]
    return maximum is None or age <= maximum


def project_catalog(authority, raw_items, context):
    return {"items": [project_item(authority, item, context=context) for item in raw_items
                      if policy_allows(item, context["contentPolicy"])]}


def cutover(request, vectors):
    minimum = vectors["minimumClientVersions"][request["product"]]
    body = {"v": 1, "readResources": 1, "minimumClientVersion": minimum,
            "minimumLibraryWire": vectors["minimumLibraryWire"]}
    supported = (request["contractVersion"] == 1
                 and request["clientVersion"] >= minimum
                 and request["libraryWire"] >= vectors["minimumLibraryWire"])
    return {"status": 200, "body": body} if supported else {
        "status": 426, "body": {"error": "update_required", **body}}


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
        assert request_forwarding(case["kind"], case["request"]) == case["forwarded"]
        if case["kind"] == "catalog":
            actual = project_catalog(case["request"]["authority"], case["input"]["metas"], context)
        elif case["kind"] == "metadata":
            actual = project_item(case["request"]["authority"], case["input"]["meta"], True,
                                  case.get("assignedInlineSourceOptionIds"), context)
        elif case["kind"] == "sources":
            actual = project_sources(case["request"]["authority"], case["input"]["streams"],
                                     case["assignedSourceOptionIds"])
            assert all("externalUrl" not in source for source in actual["sources"])
        elif case["kind"] == "subtitles":
            actual = {"tracks":[project_track(track) for track in case["input"]["subtitles"]]}
        else:
            raise AssertionError(case["kind"])
        assert actual == case["expected"], case["name"]

    for case in vectors["projectionCases"]:
        evidence.add(case["name"])
        assert project_catalog(case["authority"], case["input"]["metas"], case["context"]) == case["expected"], case["name"]
    for case in vectors["cutoverCases"]:
        evidence.add(case["name"])
        assert cutover(case["request"], vectors) == case["expected"], case["name"]

    collision = vectors["collisionCase"]
    actual = [{"namespace": authority, **collision["local"]} for authority in collision["authorities"]]
    assert actual == collision["expected"] and len({json.dumps(value, sort_keys=True) for value in actual}) == 2
    for row in vectors["compatibilityMatrix"]:
        assert row["status"] in STATES and set(row["evidence"]) <= evidence
        if row["status"] == "tested": assert row["evidence"]
    assert set(vectors["minimumClientVersions"]) == {"apple-tv", "apple-mobile", "web"}
    print(f"read-resources-v1: {len(vectors['exchanges'])} exchanges, "
          f"{len(vectors['projectionCases'])} policy cases, {len(vectors['cutoverCases'])} cutover cases, "
          f"{len(vectors['compatibilityMatrix'])} compatibility rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
