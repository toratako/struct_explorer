"""Characterize snapshot output, manifest updates and extraction failure ordering."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.indexer import pipeline as indexer
from tools.indexer.config import resolve_config
from tools.indexer.snapshot import write_dataset


class SnapshotTests(unittest.TestCase):
    def test_manifest_sorts_labels_alphabetically_ignoring_case(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            manifest = {"datasets": []}
            for name in ["Zulu", "alpha", "Beta"]:
                (output / name.lower()).mkdir()
                write_dataset(
                    output,
                    {"meta": {"id": name.lower(), "label": name}, "sources": {}},
                    None,
                    manifest,
                )
            self.assertEqual(
                [
                    entry["label"]
                    for entry in json.loads((output / "manifest.json").read_text())[
                        "datasets"
                    ]
                ],
                ["alpha", "Beta", "Zulu"],
            )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "source"
        self.output = Path(self.temp.name) / "output"
        headers = self.root / "include"
        headers.mkdir(parents=True)
        self.header = headers / "model.h"
        self.header.write_text(
            "#pragma once\n/** Note ✓ */\ntypedef struct { int value; } Model;\n"
        )
        (headers / "local.h").write_text(
            "#pragma once\ntypedef struct { char byte; } Local;\n"
        )
        (self.root / "lib").mkdir()
        (self.root / "lib/api.c").write_text(
            '#include "model.h"\nvoid write_value(Model *p) { p->value = 7; }\n'
        )
        (self.root / "lib/broken.c").write_text('#include "missing_dependency.h"\n')
        (self.root / "COPYING").write_text("Fixture source license\n")
        self.output.mkdir()
        self.manifest = self.output / "manifest.json"
        self.original_manifest = {
            "app": {"name": "Example Explorer", "shortName": "Example"},
            "datasets": [
                {
                    "id": "existing",
                    "label": "Zulu",
                    "path": "existing/index.json",
                    "plugins": {"notes": "notes.json"},
                }
            ],
        }
        self.manifest.write_text(json.dumps(self.original_manifest))

    def extract(self, **options):
        config = resolve_config(
            {
                "source": str(self.root),
                "output": str(self.output),
                "id": "fixture",
                "label": "alpha",
                "headers": ["include/model.h", "include/local.h"],
                "include_dirs": ["include"],
                "license": "COPYING",
                **options,
            }
        )
        git = {"describe": "fixture-tag", "rev-parse": "fixture-commit", "status": ""}
        with patch.object(indexer, "git", side_effect=lambda _, *args: git[args[0]]):
            return indexer.extract(config)

    def test_license_bundle_keeps_notices_and_supplemental_terms_on_regeneration(self):
        (self.root / "NOTICE").write_text("Upstream attribution ✓\n")
        terms = self.root.parent / "terms.txt"
        terms.write_text("Supplemental license terms\n")
        config = resolve_config(
            {
                "source": str(self.root),
                "output": str(self.output),
                "id": "fixture",
                "label": "Fixture",
                "headers": ["include/model.h"],
                "references": False,
                "license": "COPYING",
                "license_files": ["NOTICE", "@profile/terms.txt"],
            },
            config_directory=self.root.parent,
        )
        for _ in range(2):
            indexer.extract(config)
            text = (self.output / "fixture/LICENSE.txt").read_text()
            self.assertIn("Fixture source license\n", text)
            self.assertIn("===== NOTICE =====\n\nUpstream attribution ✓\n", text)
            self.assertEqual(text.count("Supplemental license terms"), 1)
        terms.unlink()
        before = self.manifest.read_bytes()
        with self.assertRaises(FileNotFoundError):
            indexer.extract(config)
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_snapshot_sources_references_plugins_and_manifest_replacement(self):
        with patch.object(
            indexer, "prepare_plugins", return_value={"notes": {"text": "Example"}}
        ):
            output = self.extract()
        directory = self.output / "fixture"
        data = json.loads((directory / "index.json").read_text())
        self.assertEqual(data["schemaVersion"], 1)
        self.assertEqual(data["meta"]["commit"], "fixture-commit")
        coverage = data["meta"]["referenceCoverage"]
        self.assertEqual((coverage["parsed"], coverage["total"]), (1, 2))
        self.assertEqual(coverage["skipped"][0]["file"], "lib/broken.c")
        self.assertNotIn(str(self.root), json.dumps(data))
        records = {r["name"]: r for r in data["records"]}
        field = records["Model"]["fields"][0]
        self.assertEqual(data["references"][field["id"]][0]["function"], "write_value")
        for source, filename in data["sources"].items():
            self.assertTrue(filename.endswith(".json.gz"))
            self.assertEqual(
                json.loads(gzip.decompress((directory / filename).read_bytes())),
                (self.root / source).read_text().splitlines(),
            )
        self.assertEqual(
            (directory / "LICENSE.txt").read_text(), "Fixture source license\n"
        )
        plugin_path = directory / "plugins/notes.json"
        self.assertEqual(json.loads(plugin_path.read_text()), {"text": "Example"})
        self.assertEqual(output["status"], "partial")
        self.assertEqual(output["referenceCoverage"], coverage)
        self.extract(references=False, defines=["EXTRA=1"])
        updated = json.loads((directory / "index.json").read_text())
        self.assertEqual(updated["references"], {})
        self.assertEqual(
            updated["meta"]["referenceCoverage"],
            {"parsed": 0, "total": 0, "skipped": []},
        )
        self.assertEqual(updated["meta"]["compilerArgs"][-1], "-DEXTRA=1")
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(manifest["app"], self.original_manifest["app"])
        self.assertEqual(manifest["datasets"][0]["license"], "fixture/LICENSE.txt")
        self.assertEqual(
            [d["id"] for d in manifest["datasets"]], ["fixture", "existing"]
        )
        self.assertEqual(
            manifest["datasets"][0]["plugins"], {"notes": "plugins/notes.json"}
        )
        self.assertEqual(json.loads(plugin_path.read_text()), {"text": "Example"})
        self.assertEqual(manifest["datasets"][1], self.original_manifest["datasets"][0])

    def test_plugin_data_is_independent_between_datasets(self):
        with patch.object(
            indexer,
            "prepare_plugins",
            side_effect=[
                {"notes": {"text": "First"}},
                {"notes": {"text": "Second"}},
                {},
            ],
        ):
            self.extract()
            self.extract(id="second")
            self.extract(id="plain")
        self.assertEqual(
            json.loads((self.output / "fixture/plugins/notes.json").read_text()),
            {"text": "First"},
        )
        entries = {
            e["id"]: e for e in json.loads(self.manifest.read_text())["datasets"]
        }
        second = (
            self.output
            / Path(entries["second"]["path"]).parent
            / entries["second"]["plugins"]["notes"]
        )
        self.assertEqual(json.loads(second.read_text()), {"text": "Second"})
        self.assertNotIn("plugins", entries["plain"])
        self.assertFalse((self.output / "plain/plugins").exists())

    def test_header_failure_does_not_write_a_snapshot(self):
        self.header.write_text('#include "missing_header.h"\n')
        with self.assertRaisesRegex(RuntimeError, "Header analysis failed"):
            self.extract()
        self.assertFalse((self.output / "fixture").exists())
        self.assertEqual(json.loads(self.manifest.read_text()), self.original_manifest)

    def test_separate_units_complete_opaque_types_and_keep_private_names_distinct(self):
        self.header.write_text(
            "#pragma once\nstruct Hidden;\nstruct Owner { struct Hidden *hidden; };\n"
        )
        (self.root / "lib/a.c").write_text(
            '#include "model.h"\n'
            "struct Private { int left; };\n"
            "struct A { struct Private *item; };\n"
            "int read_a(struct A *a) { return a->item->left; }\n"
        )
        (self.root / "lib/b.c").write_text(
            '#include "model.h"\n'
            "typedef struct Hidden { long value; } Hidden;\n"
            "struct Private { long right; };\n"
            "struct B { struct Private *item; };\n"
            "long read_b(struct B *b, Hidden *h) { return b->item->right + h->value; }\n"
        )
        options = {
            "headers": ["include/model.h"],
            "translation_units": ["lib/a.c", "lib/b.c"],
            "reference_globs": ["lib/a.c", "lib/b.c"],
        }
        result = self.extract(**options)
        data = json.loads((self.output / "fixture/index.json").read_text())
        records = {r["id"]: r for r in data["records"]}
        named = {r["name"]: r for r in records.values() if r["name"] != "Private"}
        self.assertEqual(named["Owner"]["fields"][0]["target"], named["Hidden"]["id"])
        self.assertEqual(named["Hidden"]["size"], 8)
        private_ids = []
        for owner, member, size, function in (
            ("A", "left", 4, "read_a"),
            ("B", "right", 8, "read_b"),
        ):
            private = records[named[owner]["fields"][0]["target"]]
            private_ids.append(private["id"])
            self.assertEqual(private["size"], size)
            field = private["fields"][0]
            self.assertEqual(field["name"], member)
            self.assertEqual(
                [r["function"] for r in data["references"][field["id"]]], [function]
            )
        self.assertNotEqual(*private_ids)
        self.assertEqual(
            result["referenceCoverage"], {"parsed": 2, "total": 2, "skipped": []}
        )
        self.assertNotIn(str(self.root), json.dumps(data))
        self.extract(**{**options, "translation_units": ["lib/b.c", "lib/a.c"]})
        reordered = json.loads((self.output / "fixture/index.json").read_text())
        self.assertEqual(records, {r["id"]: r for r in reordered["records"]})
        self.assertEqual(data["references"], reordered["references"])

    def test_failed_or_inconsistent_translation_units_preserve_existing_output(self):
        self.extract()
        before = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        with self.assertRaisesRegex(RuntimeError, "Translation unit analysis failed"):
            self.extract(translation_units=["lib/broken.c"])
        self.header.write_text(
            "#pragma once\n#ifndef WIDE\n#define WIDE 0\n#endif\n"
            "struct Conditional {\n#if WIDE\nlong value;\n#else\nint value;\n#endif\n};\n"
        )
        (self.root / "lib/wide.c").write_text('#define WIDE 1\n#include "model.h"\n')
        with self.assertRaisesRegex(ValueError, "Inconsistent definition"):
            self.extract(translation_units=["lib/wide.c"])
        after = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_shared_opaque_pointer_does_not_choose_between_private_definitions(self):
        self.header.write_text(
            "#pragma once\nstruct Private;\nstruct Owner { struct Private *p; };\n"
        )
        for file, type_ in (("a.c", "int"), ("b.c", "long")):
            (self.root / "lib" / file).write_text(
                '#include "model.h"\n' + f"struct Private {{ {type_} value; }};\n"
            )
        self.extract(
            headers=["include/model.h"],
            translation_units=["lib/a.c", "lib/b.c"],
            references=False,
        )
        data = json.loads((self.output / "fixture/index.json").read_text())
        owner = next(r for r in data["records"] if r["name"] == "Owner")
        self.assertIsNone(owner["fields"][0]["target"])
        self.assertEqual(
            sorted(r["size"] for r in data["records"] if r["name"] == "Private"), [4, 8]
        )

    def test_external_tag_does_not_link_to_an_unrelated_translation_unit(self):
        external = Path(self.temp.name) / "external.h"
        external.write_text("struct Collision { int external; };\n")
        (self.root / "lib/external.c").write_text(
            f'#include "{external}"\n'
            "struct ExternalOwner { struct Collision value; struct Collision *p; };\n"
        )
        (self.root / "lib/owned.c").write_text(
            "struct Collision { int owned; };\n"
            "struct OwnedOwner { struct Collision value; };\n"
        )
        self.extract(
            translation_units=["lib/external.c", "lib/owned.c"],
            references=False,
        )
        data = json.loads((self.output / "fixture/index.json").read_text())
        records = {r["name"]: r for r in data["records"]}
        self.assertTrue(
            all(f["target"] is None for f in records["ExternalOwner"]["fields"])
        )
        self.assertEqual(
            records["OwnedOwner"]["fields"][0]["target"], records["Collision"]["id"]
        )

    def test_plugin_failure_preserves_existing_snapshot_and_manifest(self):
        self.extract()
        before = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        with patch.object(
            indexer, "prepare_plugins", side_effect=ValueError("Invalid plugin input")
        ):
            with self.assertRaisesRegex(ValueError, "Invalid plugin input"):
                self.extract()
        after = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_invalid_manifest_does_not_write_a_snapshot(self):
        for entry in [
            None,
            {"id": "x", "label": "X", "path": "x/index.json", "plugins": []},
            {
                "id": "x",
                "label": "X",
                "path": "x/index.json",
                "plugins": {"notes": None},
            },
        ]:
            with self.subTest(entry=entry):
                self.manifest.write_text(json.dumps({"datasets": [entry]}))
                with self.assertRaisesRegex(ValueError, "Invalid dataset manifest"):
                    self.extract()
                self.assertFalse((self.output / "fixture").exists())

    def test_regeneration_switches_manifest_and_payloads_between_json_and_gzip(self):
        directory = self.output / "fixture"
        self.extract()
        original = json.loads((directory / "index.json").read_text())

        # Model a dataset generated before small sources were compressed.
        legacy_sources = {}
        for source, filename in original["sources"].items():
            zipped = directory / filename
            plain = zipped.with_suffix("")
            plain.write_bytes(gzip.decompress(zipped.read_bytes()))
            zipped.unlink()
            legacy_sources[source] = str(plain.relative_to(directory))
        (directory / "index.json").write_text(
            json.dumps({**original, "sources": legacy_sources})
        )

        with patch("tools.indexer.snapshot.GZIP_MIN_BYTES", 0):
            self.extract()

        entry = json.loads(self.manifest.read_text())["datasets"][0]
        index = self.output / entry["path"]
        compressed = json.loads(gzip.decompress(index.read_bytes()))
        for source, filename in legacy_sources.items():
            zipped = directory / compressed["sources"][source]
            self.assertEqual(
                json.loads(gzip.decompress(zipped.read_bytes())),
                (self.root / source).read_text().splitlines(),
            )
            self.assertFalse((directory / filename).exists())
        self.assertEqual(compressed["records"], original["records"])
        self.assertFalse((directory / "index.json").exists())

        self.extract()
        entry = json.loads(self.manifest.read_text())["datasets"][0]
        self.assertEqual(
            json.loads((self.output / entry["path"]).read_text()), original
        )
        self.assertFalse(index.exists())
        self.assertTrue(
            all((directory / p).is_file() for p in original["sources"].values())
        )
        self.assertFalse(list((directory / "sources").glob("*.json")))

    def test_viewer_index_tracks_replaced_or_removed_data(self):
        directory = self.output / "fixture"

        def published_view():
            manifest = json.loads(self.manifest.read_text())
            return directory / manifest["datasets"][0]["viewerIndex"]

        with patch("tools.indexer.snapshot.VIEWER_INDEX_MIN_BYTES", 0):
            self.extract()
            original = published_view()
            original_bytes = original.read_bytes()
            self.header.write_text("typedef struct { double x; int value; } Model;")
            self.extract()
            changed = published_view()
            self.assertNotEqual(original, changed)
            self.assertNotEqual(original_bytes, changed.read_bytes())
            self.assertFalse(original.exists())
            self.assertTrue((directory / "index.json").exists())

        self.extract()
        self.assertNotIn(
            "viewerIndex", json.loads(self.manifest.read_text())["datasets"][0]
        )
        self.assertFalse(changed.exists())

    def test_write_failure_reports_partial_output_and_allows_retry(self):
        write = Path.write_text

        def fail_index(path, *args, **kwargs):
            if path.name == "index.json":
                raise OSError("disk full")
            return write(path, *args, **kwargs)

        with patch.object(Path, "write_text", fail_index):
            with self.assertRaisesRegex(
                RuntimeError, "Output may be partially updated"
            ):
                self.extract()
        self.assertEqual(json.loads(self.manifest.read_text()), self.original_manifest)
        self.assertFalse((self.output / "fixture/index.json").exists())
        self.extract()
        self.assertTrue((self.output / "fixture/index.json").is_file())
        self.assertEqual(
            json.loads(self.manifest.read_text())["datasets"][0]["id"], "fixture"
        )

    def test_regeneration_without_license_removes_old_license(self):
        self.extract()
        self.extract(license=None)
        self.assertFalse((self.output / "fixture/LICENSE.txt").exists())
        self.assertTrue((self.output / "fixture/index.json").is_file())
        self.assertNotIn(
            "license", json.loads(self.manifest.read_text())["datasets"][0]
        )


if __name__ == "__main__":
    unittest.main()
