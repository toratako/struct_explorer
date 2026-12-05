"""Write source snapshots, dataset metadata and the dataset manifest."""

import gzip
import hashlib
import json
import re
from collections import Counter

GZIP_MIN_BYTES = 256 * 1024
# A second encoding pays for itself on the indexes that take seconds to parse.
VIEWER_INDEX_MIN_BYTES = 8 * 1024 * 1024


def pack_viewer_index(data):
    """Store repeated strings, row keys and constant values once per snapshot."""
    counts = Counter()

    def count_strings(row):
        for value in row.values():
            if isinstance(value, str) and len(value) >= 5:
                counts[value] += 1
            elif isinstance(value, dict):
                count_strings(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        count_strings(item)

    for record in data["records"]:
        count_strings(record)
    for uses in data["references"].values():
        for use in uses:
            count_strings(use)
    strings = {text: i for i, text in enumerate(t for t, n in counts.items() if n > 1)}
    counts.clear()
    shapes = []
    shape_ids = {}

    def pack(row):
        cells = [None]
        columns = []
        constants = []
        for key, value in row.items():
            if value is None or isinstance(value, bool) or value == "" or value == []:
                # The tuple represents an empty JSON array in this hashable key.
                constants.append((key, () if value == [] else value))
                continue
            if isinstance(value, str):
                kind = "string"
                value = strings.get(value, value)
            elif isinstance(value, dict):
                kind = "row"
                value = pack(value)
            elif isinstance(value, list) and all(isinstance(v, dict) for v in value):
                kind = "rows"
                value = [pack(v) for v in value]
            else:
                kind = "value"
            columns.append((key, kind))
            cells.append(value)
        shape = (tuple(columns), tuple(constants))
        index = shape_ids.get(shape)
        if index is None:
            index = len(shapes)
            shapes.append((columns, dict(constants)))
            shape_ids[shape] = index
        cells[0] = index
        return cells

    records = [pack(record) for record in data["records"]]
    references = {
        key: [pack(use) for use in uses] for key, uses in data["references"].items()
    }
    return {
        **data,
        "viewerEncoding": {"version": 1, "strings": list(strings), "shapes": shapes},
        "records": records,
        "references": references,
    }


def write_viewer_index(out, data):
    relative = write_snapshot_json(
        out, "viewer-index.json", pack_viewer_index(data), compact=True
    )
    file = out / relative
    with file.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()[:20]
    name = "viewer-" + digest + "".join(file.suffixes)
    file.replace(out / name)
    return name


def write_snapshot_json(out, relative, payload, *, compact=False, force_gzip=False):
    content = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":") if compact else None
    )
    raw = content.encode("utf-8")
    path = out / relative
    if not force_gzip and len(raw) < GZIP_MIN_BYTES:
        path.write_text(content, encoding="utf-8")
        return relative

    path = path.with_suffix(".json.gz")
    temporary = path.with_suffix(".gz.tmp")
    try:
        with (
            temporary.open("wb") as output,
            gzip.GzipFile(
                filename="", fileobj=output, mode="wb", compresslevel=6, mtime=0
            ) as compressed,
        ):
            compressed.write(raw)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return relative + ".gz"


def write_sources(out, sources):
    out.mkdir(parents=True, exist_ok=True)
    if sources:
        (out / "sources").mkdir(exist_ok=True)
    source_manifest = {}
    for file, lines in sorted(sources.items()):
        filename = hashlib.sha256(file.encode()).hexdigest()[:20] + ".json"
        # Small source files dominate the total size of bundled datasets.
        source_manifest[file] = write_snapshot_json(
            out, "sources/" + filename, lines, force_gzip=True
        )
    return source_manifest


def read_manifest(output):
    path = output / "manifest.json"
    if not path.exists():
        return {"datasets": []}
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict)
        or not isinstance(manifest.get("datasets"), list)
        or not all(
            isinstance(entry, dict)
            and all(isinstance(entry.get(key), str) for key in ("id", "label", "path"))
            and (
                "viewerIndex" not in entry
                or (
                    isinstance(entry["viewerIndex"], str)
                    and entry["viewerIndex"].strip()
                )
            )
            and isinstance(entry.get("plugins", {}), dict)
            and all(
                isinstance(path, str) and bool(path.strip())
                for path in entry.get("plugins", {}).values()
            )
            for entry in manifest["datasets"]
        )
    ):
        raise ValueError(f"Invalid dataset manifest: {path}")
    return manifest


def write_dataset(
    output, data, license_text, manifest, plugin_data=None, source_link=None
):
    dataset_id, label = data["meta"]["id"], data["meta"]["label"]
    out = output / dataset_id
    index = write_snapshot_json(out, "index.json", data, compact=True)
    viewer_index = (
        write_viewer_index(out, data)
        if (out / index).stat().st_size >= VIEWER_INDEX_MIN_BYTES
        else None
    )
    license_path = out / "LICENSE.txt"
    if license_text is None:
        license_path.unlink(missing_ok=True)
    else:
        license_path.write_text(license_text, encoding="utf-8")
    previous = next((v for v in manifest["datasets"] if v["id"] == dataset_id), {})
    plugins = dict(previous.get("plugins", {}))
    for name, payload in (plugin_data or {}).items():
        (out / "plugins").mkdir(exist_ok=True)
        plugins[name] = write_snapshot_json(out, f"plugins/{name}.json", payload)
    manifest["datasets"] = [v for v in manifest["datasets"] if v["id"] != dataset_id]
    entry = {"id": dataset_id, "label": label, "path": f"{dataset_id}/{index}"}
    if viewer_index:
        entry["viewerIndex"] = viewer_index
    if license_text is not None:
        entry["license"] = f"{dataset_id}/LICENSE.txt"
    if source_link is not None:
        entry["sourceLink"] = source_link
    if plugins:
        entry["plugins"] = plugins
    manifest["datasets"].append(entry)
    manifest["datasets"].sort(key=lambda x: x["label"].casefold())
    # Publish the complete manifest after both payloads exist and before
    # retiring the previous viewer index.
    temporary = output / "manifest.json.tmp"
    try:
        temporary.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temporary.replace(output / "manifest.json")
    finally:
        temporary.unlink(missing_ok=True)
    old_viewer = previous.get("viewerIndex")
    if (
        isinstance(old_viewer, str)
        and old_viewer != viewer_index
        and re.fullmatch(r"viewer-[0-9a-f]{20}\.json(?:\.gz)?", old_viewer)
    ):
        (out / old_viewer).unlink(missing_ok=True)
    # Retire the previous encoding only after all published paths are updated.
    paths = [index, *data["sources"].values()]
    paths.extend(plugins[name] for name in plugin_data or {})
    if compilation := data["meta"].get("compilationDatabase"):
        paths.append(compilation)
    for relative in paths:
        path = out / relative
        obsolete = (
            path.with_suffix("")
            if path.suffix == ".gz"
            else path.with_suffix(".json.gz")
        )
        obsolete.unlink(missing_ok=True)
