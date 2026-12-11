#!/usr/bin/env python3
"""Run versioned Stremio and neutral-contract fixture subsets."""

import argparse
import contextlib
import importlib.util
import io
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "vectors/compatibility-v1.json"
SCHEMA = ROOT / "schemas/compatibility-v1.schema.json"
STATES = {"declared", "recognized", "executable", "tested"}
STATE_LEVEL = {state: index for index, state in enumerate(("declared", "recognized", "executable", "tested"))}
SCALAR_SOURCE_FORMS = {"url", "ytId", "infoHash", "nzbUrl", "externalUrl"}
ARCHIVE_SOURCE_FORMS = {"rarUrls", "zipUrls", "7zipUrls", "tgzUrls", "tarUrls"}
MEDIA_FORMS = (SCALAR_SOURCE_FORMS - {"externalUrl"}) | ARCHIVE_SOURCE_FORMS
SOURCE_FORMS = MEDIA_FORMS | {"externalUrl"}
READ_RESOURCE_EXECUTABLE_FORMS = {"nzbUrl"} | ARCHIVE_SOURCE_FORMS
MANIFEST_FIELDS = {"id", "version", "name", "description", "types", "idPrefixes", "resources", "catalogs", "addonCatalogs", "config", "background", "logo", "contactEmail", "behaviorHints"}
META_FIELDS = {"id", "type", "name", "genres", "poster", "posterShape", "background", "logo", "description", "releaseInfo", "director", "cast", "imdbRating", "released", "trailers", "links", "videos", "runtime", "language", "country", "awards", "website", "behaviorHints"}
VIDEO_FIELDS = {"id", "title", "released", "thumbnail", "streams", "available", "episode", "season", "trailers", "overview", "startTime", "endTime", "runtime", "releaseInfo", "genres", "cast", "directors", "links", "ratings", "behaviorHints"}
STREAM_FIELDS = SOURCE_FORMS | {"fileIdx", "fileMustInclude", "servers", "name", "title", "description", "subtitles", "sources", "behaviorHints"}
MANIFEST_REQUIRED = {"id", "version", "name", "description", "resources", "types", "catalogs"}
RESOURCE_FIELDS = {"name", "types", "idPrefixes"}
CATALOG_FIELDS = {"type", "id", "name", "extra"}
EXTRA_FIELDS = {"name", "isRequired", "options", "optionsLimit"}


def keep(value, fields):
    return {key: value[key] for key in value if key in fields}


def standard_stream(value):
    result = keep(value, STREAM_FIELDS)
    if "subtitles" in result:
        result["subtitles"] = [keep(item, {"id", "url", "lang", "label"}) for item in result["subtitles"]]
    return result


def standard_meta(value):
    result = keep(value, META_FIELDS)
    if "videos" in result:
        videos = []
        for value in result["videos"]:
            video = keep(value, VIDEO_FIELDS)
            if "streams" in video:
                video["streams"] = [standard_stream(item) for item in video["streams"]]
            videos.append(video)
        result["videos"] = videos
    return result


def standard_manifest(value):
    result = keep(value, MANIFEST_FIELDS)
    result["resources"] = [item if isinstance(item, str) else keep(item, RESOURCE_FIELDS)
                           for item in result["resources"]]
    catalogs = []
    for catalog in result["catalogs"]:
        catalog = keep(catalog, CATALOG_FIELDS)
        if "extra" in catalog:
            catalog["extra"] = [keep(item, EXTRA_FIELDS) for item in catalog["extra"]]
        catalogs.append(catalog)
    result["catalogs"] = catalogs
    return result


def run_den_manifest(case):
    manifest = case["manifest"]
    projected = standard_manifest(manifest)
    assert projected == case["standardExpected"], case["id"]
    assert MANIFEST_REQUIRED <= set(projected), case["id"]
    assert all(key.startswith("den") for key in set(manifest) - set(projected)), case["id"]
    assert all(isinstance(item, str) or isinstance(item.get("name"), str) for item in projected["resources"])
    assert all(isinstance(catalog.get(key), str) for catalog in projected["catalogs"]
               for key in ("type", "id", "name")), case["id"]


def standard_response(resource, value):
    if resource == "catalog":
        return {"metas": [standard_meta(item) for item in value["metas"]]}
    if resource == "meta":
        return {"meta": standard_meta(value["meta"])}
    if resource == "stream":
        return {"streams": [standard_stream(item) for item in value["streams"]]}
    if resource == "subtitles":
        return {"subtitles": [keep(item, {"id", "url", "lang", "label"}) for item in value["subtitles"]]}
    raise AssertionError(f"unknown standard resource: {resource}")


def valid_source_forms(stream):
    forms = {key for key in SCALAR_SOURCE_FORMS
             if isinstance(stream.get(key), str) and stream[key].strip()}
    forms.update(key for key in ARCHIVE_SOURCE_FORMS
                 if isinstance(stream.get(key), list) and stream[key]
                 and all(isinstance(item, dict)
                         and isinstance(item.get("url"), str)
                         and item["url"].strip()
                         for item in stream[key]))
    return forms


def source_feature_form(feature):
    return next((form for form in SOURCE_FORMS
                 if feature == f"source.{form}" or feature.startswith(f"source.{form}-")), None)


def source_status(case, routes, raw_routes=None):
    form = source_feature_form(case["feature"])
    status = "recognized" if form in valid_source_forms(case["stream"]) else "declared"
    if "endToEndRoute" in case:
        projected = routes[case["endToEndRoute"]]
        raw = raw_routes[case["endToEndRoute"]]
        assert status == "recognized" and isinstance(case["stream"].get("denSource"), dict)
        assert "denSourcePresentation" in raw and "denSourcePresentation" not in projected
        assert any(stream.get(form) == case["stream"][form]
                   and isinstance(stream.get("denSource"), dict)
                   and all(stream["denSource"].get(key) == value
                           for key, value in case["stream"]["denSource"].items())
                   for stream in raw["streams"])
        assert any(stream.get(form) == case["stream"][form] and "denSource" not in stream
                   for stream in projected["streams"])
        status = "tested"
    return status


def read_resource_source_states(module):
    vectors = json.loads(module.VECTORS.read_text())
    case = next(case for case in vectors["exchanges"] if case["kind"] == "sources")
    actual = module.project_sources(case["request"]["authority"], case["input"]["streams"],
                                    case["assignedSourceOptionIds"])
    assert actual == case["expected"]
    forms = set().union(*(valid_source_forms(stream) for stream in case["input"]["streams"]))
    promoted = forms & READ_RESOURCE_EXECUTABLE_FORMS
    assert promoted == READ_RESOURCE_EXECUTABLE_FORMS
    return {f"source.{form}": "executable" for form in promoted}


def run_stremio(path):
    vectors = json.loads(path.read_text())
    assert vectors["version"] == 1 and len(vectors["addons"]) >= 2
    full = vectors["addons"][0]
    assert keep(full["manifest"], MANIFEST_FIELDS) == {key: value for key, value in full["manifest"].items() if not key.startswith("den")}
    routes, raw_routes = {}, {}
    for route in full["routes"]:
        raw_routes[route["id"]] = route["response"]
        routes[route["id"]] = standard_response(route["resource"], route["response"])
        assert routes[route["id"]] == route["standardExpected"], route["id"]

    authorities = [addon["authority"] for addon in vectors["addons"]]
    local = vectors["identity"]["local"]
    assert [{"namespace": authority, **local} for authority in authorities] == vectors["identity"]["expected"]

    activity = load_module(ROOT / "tools/validate_activity_events.py")
    context = vectors["eventContext"]
    enabled = [event for event in full["events"] if event["enabled"]]
    for case in enabled:
        event = dict(case["event"])
        if event["kind"] in {"play", "progress"}:
            event["video"] = context["video"]
        locator = context["locator"] if "video" in event else context["contentLocator"]
        assert activity.project(event, context["identity"], context["video"], locator) == case["expected"]

    for case in vectors["sourceForms"]:
        assert source_status(case, routes, raw_routes) == case["expectedStatus"], case["feature"]
    for case in vectors["denManifests"]:
        run_den_manifest(case)
    actual = {"addons": len(vectors["addons"]), "routes": len(full["routes"]),
              "events": len(enabled), "sourceForms": len(vectors["sourceForms"]),
              "denManifests": len(vectors["denManifests"])}
    assert actual == vectors["expected"]
    return actual, {case["feature"]: case["expectedStatus"] for case in vectors["sourceForms"]}


def load_module(path):
    spec = importlib.util.spec_from_file_location(f"compat_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_corpus(corpus):
    schema = json.loads(SCHEMA.read_text())
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert set(corpus) == {"version", "upstream", "fixtures", "matrix"} and corpus["version"] == 1
    upstream = corpus["upstream"]
    assert set(upstream) == {"name", "repository", "revision", "documents"}
    assert upstream["name"] == "Stremio Addon Protocol"
    assert upstream["repository"] == "https://github.com/Stremio/stremio-addon-sdk"
    assert re.fullmatch(r"[0-9a-f]{40}", upstream["revision"]) and upstream["documents"]

    fixture_ids, subsets = set(), set()
    for fixture in corpus["fixtures"]:
        assert set(fixture) == {"id", "version", "kind", "path", "subsets", "evidence", "expected"}
        assert fixture["id"] not in fixture_ids and fixture["version"] >= 1
        assert fixture["kind"] in {"stremio", "python"} and fixture["evidence"] in {"recognized", "executable", "end-to-end"}
        assert fixture["subsets"] and (ROOT / fixture["path"]).is_file()
        fixture_ids.add(fixture["id"]); subsets.update(fixture["subsets"])

    features = set()
    by_id = {fixture["id"]: fixture for fixture in corpus["fixtures"]}
    for row in corpus["matrix"]:
        assert set(row) == {"feature", "status", "evidence"} and row["feature"] not in features
        assert row["status"] in STATES and set(row["evidence"]) <= fixture_ids
        if row["status"] == "executable":
            assert row["evidence"] and any(by_id[item]["evidence"] == "executable"
                                           for item in row["evidence"])
            if row["feature"].startswith("source."):
                assert "read-resources-v1" in row["evidence"]
        if row["status"] == "tested":
            assert row["evidence"] and any(by_id[item]["evidence"] == "end-to-end" for item in row["evidence"])
        features.add(row["feature"])
    return subsets


def run_fixture(fixture):
    path = ROOT / fixture["path"]
    if fixture["kind"] == "stremio":
        actual, source_states = run_stremio(path)
        assert actual == fixture["expected"]
        return actual, source_states
    module = load_module(path)
    with contextlib.redirect_stdout(io.StringIO()):
        code = module.main()
    actual = {"exitCode": code}
    assert actual == fixture["expected"]
    source_states = read_resource_source_states(module) if fixture["id"] == "read-resources-v1" else {}
    return actual, source_states


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subset", action="append", help="run only fixtures tagged with this subset; repeatable")
    parser.add_argument("--list-subsets", action="store_true")
    parser.add_argument("--json", action="store_true", help="print a stable JSON result")
    args = parser.parse_args(argv)
    corpus = json.loads(CORPUS.read_text())
    subsets = validate_corpus(corpus)
    if args.list_subsets:
        print("\n".join(sorted(subsets)))
        return 0
    requested = set(args.subset or subsets)
    unknown = requested - subsets
    if unknown:
        parser.error("unknown subset(s): " + ", ".join(sorted(unknown)))
    selected = [fixture for fixture in corpus["fixtures"] if requested & set(fixture["subsets"])]
    results, source_states = [], {}
    for fixture in selected:
        actual, states = run_fixture(fixture)
        results.append({"id": fixture["id"], "version": fixture["version"], "output": actual})
        source_states.update(states)
    matrix = {row["feature"]: row["status"] for row in corpus["matrix"]}
    assert all(STATE_LEVEL[matrix[feature]] >= STATE_LEVEL[status]
               for feature, status in source_states.items())
    selected_ids = {fixture["id"] for fixture in selected}
    for row in corpus["matrix"]:
        if (row["feature"].startswith("source.") and row["status"] == "executable"
                and "read-resources-v1" in selected_ids):
            assert source_states.get(row["feature"]) == "executable"
    output = {"corpusVersion": 1, "subsets": sorted(requested), "fixtures": results}
    print(json.dumps(output, sort_keys=True, separators=(",", ":")) if args.json
          else f"compatibility-v1: {len(results)} fixtures passed ({', '.join(sorted(requested))})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
