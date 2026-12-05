"""Generate isolated C datasets; browser scenarios never read bundled samples."""

import atexit
import gzip
import json
import shutil
import tempfile
from functools import cache
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract

SOURCE = Path(__file__).parents[2] / "fixtures/browser"
BRANCH_COUNT = 24
# Catalog + branches + two leaves per branch + shared + management + enum + identity.
CATALOG_NODES = 3 * BRANCH_COUNT + 5
# Catalog fields + three links per branch + two management links + shared cycle.
CATALOG_EDGES = 4 * BRANCH_COUNT + 4


@cache
def fixture_directory(*, reference_owners=0):
    temporary = tempfile.TemporaryDirectory(prefix="struct-explorer-fixtures-")
    atexit.register(temporary.cleanup)
    base = Path(temporary.name)
    output = base / "data"
    for version in (1, 2):
        source = base / f"source-{version}"
        shutil.copytree(SOURCE, source)
        # Each branch has two distinct leaves and a shared target with a cycle.
        # Keep a substantial graph without checking in repetitive declarations.
        branches = [
            "#pragma once",
            f"/* Fixture version {version}. */",
            "typedef struct shared { struct shared *next; unsigned value; } shared_t;",
        ]
        for index in range(BRANCH_COUNT):
            branches.extend(
                [
                    f"typedef struct leaf_a_{index} {{ unsigned value; }} leaf_a_{index}_t;",
                    f"typedef struct leaf_b_{index} {{ unsigned value; }} leaf_b_{index}_t;",
                    f"typedef struct branch_{index} {{",
                    f"    leaf_a_{index}_t first;",
                    f"    leaf_b_{index}_t second[2];",
                    "    shared_t *shared;",
                    f"}} branch_{index}_t;",
                ]
            )
        branches.extend(
            ["typedef struct catalog {", "    management_t management_fields;"]
            + [f"    branch_{i}_t branch_{i};" for i in range(BRANCH_COUNT)]
            + [
                "    unsigned child_index_1;",
                "    unsigned child_index_3;",
                f"    unsigned char reserved[{version * 32}];",
                "} catalog_t;",
            ]
        )
        branches.extend(
            ["typedef struct large_record {"]
            + [f"    unsigned value_{i};" for i in range(544)]
            + ["    shared_t *last_link;", "} large_record_t;"]
        )
        branches.extend(
            ["typedef enum large_enum {"]
            + [f"    LARGE_VALUE_{i}," for i in range(64)]
            + [
                "} large_enum_t;",
                "typedef struct enum_holder { large_enum_t value; } enum_holder_t;",
            ]
        )
        (source / "branches.h").write_text("\n".join(branches) + "\n")
        # Source snapshots differ too, so switching versions exercises cache reset.
        types = source / "types.h"
        types.write_text(f"/* Fixture version {version}. */\n" + types.read_text())
        if reference_owners:
            references = [
                "#pragma once",
                "typedef struct reference_target { unsigned value; } reference_target_t;",
                "typedef struct ten_references { unsigned value; } ten_references_t;",
                "typedef struct eleven_references { unsigned value; } eleven_references_t;",
                "typedef struct reference_threshold_owner {",
                *[f"    ten_references_t ten_{i};" for i in range(10)],
                *[f"    eleven_references_t eleven_{i};" for i in range(11)],
                "} reference_threshold_owner_t;",
            ]
            for i in range(reference_owners):
                references.append(
                    f"typedef struct reference_owner_{i} {{ "
                    "reference_target_t *primary; reference_target_t *backup; "
                    f"}} reference_owner_{i}_t;"
                )
            (source / "referrers.h").write_text("\n".join(references) + "\n")
            types.write_text(types.read_text() + '#include "referrers.h"\n')
        id_ = f"fixture-v{version}"
        annotations = source / "annotations.json"
        annotations.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "relations": [
                        {
                            "owner": {"name": "owner_t", "file": "relations.h"},
                            "field": "items",
                            "target": {"name": "item_t", "file": "relations.h"},
                            "evidence": [
                                {
                                    "file": "containers.c",
                                    "line": 2,
                                    "text": (source / "containers.c")
                                    .read_text()
                                    .splitlines()[1],
                                }
                            ],
                        }
                    ],
                }
            )
        )
        result = extract(
            resolve_config(
                {
                    "source": str(source),
                    "output": str(output),
                    "id": id_,
                    # The shared scenarios open the current snapshot first.
                    "label": "Current (2.0)" if version == 2 else "Previous (1.0)",
                    "headers": ["types.h"],
                    "include_dirs": ["."],
                    "target": "x86_64-unknown-linux-gnu",
                    "source_url_template": "https://code.example.org/fixture/{revision}/{path}#L{line}",
                    "source_revision": f"v{version}",
                    "annotations": str(annotations) if version == 2 else None,
                }
            )
        )
        assert result["status"] == "ok", result
        index = output / id_ / "index.json"
        if not index.exists():
            index = index.with_suffix(".json.gz")
        compressed = index.suffix == ".gz"
        raw = index.read_bytes()
        data = json.loads(gzip.decompress(raw) if compressed else raw)
        data["meta"].update(commit=f"v{version}-test", version=f"v{version}")
        raw = json.dumps(data).encode()
        index.write_bytes(gzip.compress(raw, mtime=0) if compressed else raw)
    return output


def open_app(page, url, *, fixture_output=None, **options):
    """Serve only generated snapshots, including on reload and version switches."""
    output = fixture_output or fixture_directory()

    def serve(route):
        relative = unquote(urlsplit(route.request.url).path.split("/data/", 1)[1])
        path = (output / relative).resolve()
        if path.is_relative_to(output) and path.is_file():
            route.fulfill(path=str(path))
        else:
            route.fulfill(status=404, body="Missing fixture")

    page.route("**/data/**", serve)
    return page.goto(url, **options)


def dataset(id_, *, fixture_output=None):
    output = fixture_output or fixture_directory()
    manifest = json.loads((output / "manifest.json").read_text())
    entry = next(entry for entry in manifest["datasets"] if entry["id"] == id_)
    path = output / entry["path"]
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def source_snapshot(id_, source):
    directory = fixture_directory() / id_
    path = directory / dataset(id_)["sources"][source]
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def source_url(id_, source, line):
    manifest = json.loads((fixture_directory() / "manifest.json").read_text())
    entry = next(entry for entry in manifest["datasets"] if entry["id"] == id_)
    link = entry["sourceLink"]
    return (
        link["urlTemplate"]
        .replace(
            "{revision}",
            quote(link.get("revision", dataset(id_)["meta"]["commit"]), safe=""),
        )
        .replace("{path}", quote(source, safe="/"))
        .replace("{line}", str(line))
    )
