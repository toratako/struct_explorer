"""Resolve explicit container annotations without changing declared C types."""

import json
from pathlib import Path

from .source_metadata import read_lines


def _relations(path):
    if path is None:
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or type(payload.get("schemaVersion")) is not int
        or payload.get("schemaVersion") != 1
        or not isinstance(payload.get("relations"), list)
    ):
        raise ValueError("Annotations require schemaVersion 1 and a relations array")

    return payload["relations"]


def _evidence(item, root, sources):
    evidence = item.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("Container annotations require source evidence")
    locations = []
    for location in evidence:
        if not isinstance(location, dict):
            raise ValueError("Annotation evidence must be an object")
        file = location.get("file")
        line = location.get("line")
        end = location.get("endLine", line)
        text = location.get("text")
        if (
            not isinstance(file, str)
            or not file
            or Path(file).is_absolute()
            or ".." in Path(file).parts
            or not (root / file).resolve().is_relative_to(root)
            or type(line) is not int
            or type(end) is not int
            or not 1 <= line <= end
            or not isinstance(text, str)
            or not text.strip()
        ):
            raise ValueError(f"Invalid annotation evidence: {location}")
        if file not in sources:
            sources[file] = read_lines(root / file, "utf-8", "strict")
        lines = sources[file]
        actual = "\n".join(s.strip() for s in lines[line - 1 : end])
        if end > len(lines) or actual != text.strip():
            raise ValueError(f"Stale annotation evidence: {file}:{line}-{end}")
        locations.append(dict(file=file, line=line, endLine=end, text=actual))
    return locations


def validate_annotation_evidence(path, root):
    sources = {}
    for item in _relations(path):
        if not isinstance(item, dict):
            raise ValueError("Annotation relation must be an object")
        _evidence(item, root, sources)


def resolve_annotations(path, records, root, sources):
    def record_for(selector):
        if (
            not isinstance(selector, dict)
            or not isinstance(selector.get("name"), str)
            or not selector["name"].strip()
            or not isinstance(selector.get("file"), str)
            or not selector["file"].strip()
        ):
            raise ValueError("Annotation type selectors require name and file")
        matches = [
            r
            for r in records
            if selector["name"] in [r["name"], r["tag"], *r["aliases"]]
            and selector["file"] == r["location"]["file"]
        ]
        if len(matches) != 1:
            raise ValueError(f"Annotation type must match one declaration: {selector}")
        return matches[0]

    result, seen = [], set()
    for item in _relations(path):
        if not isinstance(item, dict):
            raise ValueError("Annotation relation must be an object")
        owner = record_for(item.get("owner"))
        target = record_for(item.get("target"))
        fields = [f for f in owner["fields"] if f["name"] == item.get("field")]
        if len(fields) != 1:
            raise ValueError(f"Annotation field must match once: {item.get('field')}")
        key = (owner["id"], fields[0]["id"], target["id"])
        if key in seen:
            raise ValueError(f"Duplicate container annotation: {key}")
        seen.add(key)
        locations = _evidence(item, root, sources)
        result.append(
            dict(owner=key[0], field=key[1], target=key[2], evidence=locations)
        )
    return result
