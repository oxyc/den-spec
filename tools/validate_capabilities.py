#!/usr/bin/env python3
"""Reference implementation of capabilities-v1 (the manifest's `denCapabilities`), checked against its vectors."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors/capabilities-v1.json"
FIELD = "denCapabilities"
ATLAS = "com.den.atlas"
HEARTH = "com.den.hearth"
# §2: each name and the id that implied it before the field.
LEGACY_IDS = {
    "dataset": ATLAS,
    "playbackSessions": HEARTH,
    "readResources": HEARTH,
    "jobs": HEARTH,
    "activity": HEARTH,
    "trailers": HEARTH,
    "wakeController": HEARTH,
    "segmentScan": HEARTH,
}
# §5: what each first-party addon declares on every manifest.
EMITTERS = {ATLAS: ["dataset"], HEARTH: [name for name, legacy in LEGACY_IDS.items() if legacy == HEARTH]}


def declared(manifest):
    """§1: the declared names, or None when the field is absent or isn't a list of strings."""
    value = manifest.get(FIELD) if isinstance(manifest, dict) else None
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        return None
    return set(value)


def supports(manifest, name):
    """§3: a present field decides alone; otherwise the pre-capability id rule."""
    names = declared(manifest)
    if names is not None:
        return name in names
    return isinstance(manifest, dict) and manifest.get("id") == LEGACY_IDS[name]


def check(vectors):
    errors = []
    if vectors.get("spec") != "capabilities-v1":
        errors.append("spec must be capabilities-v1")
    if vectors.get("names") != list(LEGACY_IDS):
        errors.append(f"names must be {list(LEGACY_IDS)}")
    if vectors.get("legacyIds") != LEGACY_IDS:
        errors.append("legacyIds disagree with §2")
    if vectors.get("emitters") != EMITTERS:
        errors.append("emitters disagree with §5")
    # §5/§6: an emitter's list must answer every name exactly as its id did, or an old client and a new one differ.
    for emitter, names in EMITTERS.items():
        for name in LEGACY_IDS:
            with_field = supports({"id": emitter, FIELD: names}, name)
            by_id = supports({"id": emitter}, name)
            if with_field != by_id:
                errors.append(f"{emitter} declares {name}={with_field} but its id implied {by_id}")
    seen = set()
    for case in vectors.get("cases", []):
        label = case.get("name", "?")
        if label in seen:
            errors.append(f"duplicate case {label!r}")
        seen.add(label)
        expected = case.get("supports")
        if not isinstance(expected, list) or any(name not in LEGACY_IDS for name in expected):
            errors.append(f"{label}: supports must list known names")
            continue
        got = [name for name in LEGACY_IDS if supports(case.get("manifest"), name)]
        if got != [name for name in LEGACY_IDS if name in expected]:
            errors.append(f"{label}: expected {sorted(expected)}, got {sorted(got)}")
    if not seen:
        errors.append("no cases")
    return errors


def main():
    errors = check(json.loads(VECTORS.read_text()))
    for error in errors:
        print(f"capabilities-v1: {error}", file=sys.stderr)
    if not errors:
        print("capabilities-v1: ok")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
