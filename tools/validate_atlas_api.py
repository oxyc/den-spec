#!/usr/bin/env python3
"""Check atlas-api-v1: the route table, the envelope schema, the filter canonical cases and the wire file agree.

`--schema <file>` compares the route table with a /index/schema.json captured from a running den-atlas and lists
the routes either side lacks, so a new atlas route reaches the contract.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIRE = ROOT / "wire/atlas-api-v1.md"
VECTORS = ROOT / "vectors/atlas-api-v1.json"
SCHEMA = ROOT / "schemas/atlas-api-v1.schema.json"
CANONICAL = ROOT / "vectors/atlas-filter-canonical-v1.json"
SNAPSHOT = ROOT / "tools/fixtures/atlas-index-schema-routes.json"

FILTER_URL = re.compile(r"^/index/filter/(movie|series|all)/[a-z/]+\.json(\?.*)?$")
SLUG = re.compile(r"^[a-z][a-z_]*$")
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


def conforms(value, schema, defs, at="$"):
    """The JSON Schema subset the atlas-api schema uses; raises AssertionError naming the first mismatch."""
    if "$ref" in schema:
        return conforms(value, defs[schema["$ref"].rsplit("/", 1)[1]], defs, at)
    if "const" in schema:
        assert value == schema["const"], f"{at}: {value!r} is not {schema['const']!r}"
    if "enum" in schema:
        assert value in schema["enum"], f"{at}: {value!r} not in {schema['enum']}"
    kind = schema.get("type")
    if kind == "integer":
        assert isinstance(value, int) and not isinstance(value, bool), f"{at}: not an integer"
    elif kind:
        assert isinstance(value, TYPES[kind]), f"{at}: not {kind}"
    if "minimum" in schema:
        assert value >= schema["minimum"], f"{at}: below {schema['minimum']}"
    if "maximum" in schema:
        assert value <= schema["maximum"], f"{at}: above {schema['maximum']}"
    if "pattern" in schema:
        assert re.search(schema["pattern"], value), f"{at}: {value!r} does not match {schema['pattern']}"
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            conforms(item, schema["items"], defs, f"{at}[{index}]")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            assert key in value, f"{at}: missing {key}"
        properties = schema.get("properties", {})
        patterns = schema.get("patternProperties", {})
        for key, item in value.items():
            if key in properties:
                conforms(item, properties[key], defs, f"{at}.{key}")
                continue
            matched = [p for p in patterns if re.search(p, key)]
            for pattern in matched:
                conforms(item, patterns[pattern], defs, f"{at}.{key}")
            if not matched and schema.get("additionalProperties") is False:
                raise AssertionError(f"{at}: unexpected key {key}")


def normalized_key(key):
    return "".join(ch for ch in key if ch.isascii() and ch.isalnum()).lower()


def prose_refused(keys, prohibited):
    """wire §11: a key that normalises to a prohibited word refuses the body."""
    return any(normalized_key(key) in prohibited for key in keys)


def template(path):
    """A path with every {parameter} made the same, so atlas's {type} and the table's {scope} compare equal."""
    return re.sub(r"\{[^}]*\}", "{}", path)


def wire_routes(text):
    """The wire file with its <parameter> placeholders written as template() writes them."""
    text = text.replace("[/<extra>]", "").replace("\\|", "|")
    return re.sub(r"<[^<>`]*>", "{}", text)


def drift(table, captured):
    """Routes in a captured /index/schema.json `routes` the table lacks, and table routes the capture names
    nothing for. Only the capture's routes are compared: it leaves out /metrics, the Stremio routes and others by
    design, so the second list holds only routes under the prefixes the capture covers. A table route marked
    `inIndexSchema: false` is one atlas serves without listing it there."""
    listed = [r for r in table["routes"] if r.get("inIndexSchema", True)]
    ours = {(r["method"], template(r["path"])) for r in listed}
    ours |= {(r["method"], template(r["alias"])) for r in listed if "alias" in r}
    theirs = {(r["method"], template(r["path"])) for r in captured["routes"]}
    covered = ("/index/", "/recommend", "/airing")
    missing = sorted(theirs - ours)
    extra = sorted(
        (method, path) for method, path in ours - theirs
        if path.startswith(covered) and not path.startswith("/index/plot/")
    )
    return missing, extra


def check_table(table, schema, wire_text):
    defs = schema["$defs"]
    assert table["version"] == 1 and table["contract"] == "atlas-api/1"
    seen = set()
    for route in table["routes"]:
        conforms(route, defs["route"], defs, f"route {route.get('method')} {route.get('path')}")
        key = (route["method"], route["path"])
        assert key not in seen, f"duplicate route {key}"
        seen.add(key)
        for gate in route["gate"].split("|"):
            assert gate in table["gates"], f"{key}: unknown gate {gate}"
        assert route["statuses"] == sorted(set(route["statuses"])), f"{key}: statuses sorted, once each"
        if isinstance(route.get("returns"), str):
            assert route["returns"] in defs, f"{key}: no envelope {route['returns']}"
        for reason in route.get("degraded", []):
            assert reason in table["degradedHeaderValues"], f"{key}: degraded {reason} not declared"
        assert template(route["path"]) in wire_routes(wire_text), f"{key}: the wire file never names this route"
    assert set(table["readyFailsOn"]) <= set(table["healthReasons"])
    for reason in table["healthReasons"] + table["degradedHeaderValues"]:
        assert SLUG.fullmatch(reason) and f"`{reason}`" in wire_text, f"{reason}: not in the wire file"
    codes = [entry["error"] for entry in table["errors"]]
    assert len(codes) == len(set(codes))
    for code in codes:
        assert SLUG.fullmatch(code) and f"`{code}`" in wire_text, f"error {code}: not in the wire file"
    for name in table["policyParameters"]:
        assert f"`{name}`" in wire_text
    guard = table["proseGuard"]
    for word in guard["prohibited"]:
        assert word == normalized_key(word) and f"`{word}`" in wire_text
    for path in guard["exempt"]:
        assert f"`{path}`" in wire_text
    for case in guard["cases"]:
        assert prose_refused(case["keys"], set(guard["prohibited"])) == case["refused"], case
    for name, examples in table["examples"].items():
        for example in examples:
            conforms(example, defs[name], defs, f"example {name}")
            if name == "errorBody":
                assert example["error"] in codes, example
            if name == "healthBody" and "reason" in example:
                assert example["reason"] in table["healthReasons"], example
    return len(table["routes"])


def check_canonical(fixture):
    """The filter canonical cases: well-formed, canonical URLs are fixed points, refused URLs are no case's
    canonical, and no URL is listed twice."""
    assert set(fixture) == {"about", "cases", "refused"}
    canon = {}
    for case in fixture["cases"]:
        assert set(case) == {"url", "canonical"}, case
        assert FILTER_URL.fullmatch(case["url"]) and FILTER_URL.fullmatch(case["canonical"]), case
        assert case["url"] not in canon, f"listed twice: {case['url']}"
        canon[case["url"]] = case["canonical"]
    for url, canonical in canon.items():
        assert canon.get(canonical, canonical) == canonical, f"{url}: its canonical {canonical} is not canonical"
    canonicals = set(canon.values())
    for url in fixture["refused"]:
        assert FILTER_URL.fullmatch(url), url
        assert url not in canon and url not in canonicals, f"refused yet answered: {url}"
    assert len(fixture["refused"]) == len(set(fixture["refused"]))
    return len(canon), len(fixture["refused"])


def main(argv=()):
    table = json.loads(VECTORS.read_text())
    schema = json.loads(SCHEMA.read_text())
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    routes = check_table(table, schema, WIRE.read_text())
    cases, refused = check_canonical(json.loads(CANONICAL.read_text()))
    captured_path = Path(argv[argv.index("--schema") + 1]) if "--schema" in argv else SNAPSHOT
    missing, extra = drift(table, json.loads(captured_path.read_text()))
    for method, path in missing:
        print(f"atlas serves {method} {path}; the contract does not name it", file=sys.stderr)
    for method, path in extra:
        print(f"the contract names {method} {path}; atlas's schema does not", file=sys.stderr)
    if missing or extra:
        return 1
    print(f"atlas-api-v1: {routes} routes, {cases} canonical cases, {refused} refused")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
