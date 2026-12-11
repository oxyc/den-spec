#!/usr/bin/env python3
"""Check vectors/edge-api-v1.json, den-edge's route table, against wire/edge-api-v1.md."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/edge-api-v1.json"
WIRE = ROOT / "wire/edge-api-v1.md"
CONTRACT = "edge-api/1"
METHODS = {"GET", "POST", "PUT", "DELETE"}
UNKNOWN_MEMBERS = {"refused", "ignored"}


def headings(wire):
    """The section numbers the file has, `2` and `4.3` alike."""
    return set(re.findall(r"^#{2,3} (\d+(?:\.\d+)?)\.? ", wire, re.MULTILINE))


def error_codes(wire):
    """Every code §7's table names; a row may name several, comma-separated."""
    section = wire.split("## 7. Error codes", 1)[1].split("\n## ", 1)[0]
    codes = {}
    for row in section.splitlines():
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        if len(cells) < 2 or not cells[1].isdigit():
            continue
        for code in re.findall(r"`([a-z_]+)`", cells[0]):
            codes[code] = int(cells[1])
        # A code with two statuses (none today) would need its own row.
    return codes


def static_prefix(path):
    """The literal part of a path template before its first parameter."""
    return path.split("{", 1)[0]


def check_table(table, wire):
    errors = []
    if table.get("contract") != CONTRACT or f"`{CONTRACT}`" not in wire:
        errors.append(f"contract must be {CONTRACT} in both files")
    faces, auth = set(table.get("faces", [])), set(table.get("auth", []))
    sections = headings(wire)
    codes = error_codes(wire)
    used = set()
    seen = set()
    for route in table.get("routes", []):
        path = route.get("path", "")
        label = path or "?"
        if path in seen:
            errors.append(f"{label}: listed twice")
        seen.add(path)
        if not path.startswith("/"):
            errors.append(f"{label}: path must start with /")
        prefix = static_prefix(path)
        if prefix not in wire.replace("<", "{"):
            errors.append(f"{label}: wire/edge-api-v1.md never names {prefix!r}")
        methods = route.get("methods", [])
        if not methods or not set(methods) <= METHODS:
            errors.append(f"{label}: methods must be a non-empty subset of {sorted(METHODS)}")
        if route.get("auth") not in auth:
            errors.append(f"{label}: auth {route.get('auth')!r} is not declared")
        if not route.get("faces") or not set(route["faces"]) <= faces:
            errors.append(f"{label}: faces must be a non-empty subset of {sorted(faces)}")
        section = route.get("section")
        if section not in sections and section.split(".")[0] not in sections:
            errors.append(f"{label}: no section {section} in the wire file")
        statuses = route.get("statuses", [])
        if statuses != sorted(set(statuses)) or not all(isinstance(s, int) and 100 <= s <= 599 for s in statuses):
            errors.append(f"{label}: statuses must be sorted, unique HTTP statuses")
        for code in route.get("errors", []):
            used.add(code)
            if code not in codes:
                errors.append(f"{label}: error {code!r} is not in §7")
            elif codes[code] not in statuses:
                errors.append(f"{label}: error {code!r} is a {codes[code]} the route does not list")
        if "unknownMembers" in route and route["unknownMembers"] not in UNKNOWN_MEMBERS:
            errors.append(f"{label}: unknownMembers must be one of {sorted(UNKNOWN_MEMBERS)}")
        for member in route.get("required", []):
            if f"`{member}`" not in wire:
                errors.append(f"{label}: required member {member!r} is not in the wire file")
    for code in sorted(set(codes) - used - {"method_not_allowed"}):
        errors.append(f"§7 names {code!r} but no route can answer it")
    return errors


def main():
    errors = check_table(json.loads(VECTORS.read_text()), WIRE.read_text())
    for error in errors:
        print(f"edge-api-v1: {error}", file=sys.stderr)
    if not errors:
        print("edge-api-v1: ok")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
