"""Annotations bind to declarations and verified source without changing C types."""

import copy
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "types.h").write_text(
            "struct Item { int value; };\n"
            "struct Bag { void *head; };\n"
            "struct Owner { struct Bag items; };\n"
        )
        (self.root / "insert.c").write_text(
            '#include "types.h"\n'
            "void insert(struct Owner *o, struct Item *i) { o->items.head = i; }\n"
        )
        self.relation = {
            "owner": {"name": "Owner", "file": "types.h"},
            "field": "items",
            "target": {"name": "Item", "file": "types.h"},
            "evidence": [
                {
                    "file": "insert.c",
                    "line": 2,
                    "text": "void insert(struct Owner *o, struct Item *i) { o->items.head = i; }",
                }
            ],
        }
        self.annotations = self.root / "annotations.json"
        self.output = self.root / "out"
        self.config = resolve_config(
            {
                "source": str(self.root),
                "output": str(self.output),
                "id": "fixture",
                "label": "Fixture",
                "headers": ["types.h"],
                "references": False,
            }
        )

    def generate(self, relation):
        self.annotations.write_text(
            json.dumps({"schemaVersion": 1, "relations": [relation]})
        )
        # Exercise configuration-relative paths from an unrelated working directory.
        configured = resolve_config(
            {
                "source": str(self.root),
                "output": str(self.output),
                "id": "fixture",
                "label": "Fixture",
                "headers": ["types.h"],
                "references": False,
            },
            {"annotations": "annotations.json"},
            self.root,
        )
        return extract(configured)

    def test_annotation_and_evidence_are_saved_without_changing_declared_links(self):
        self.generate(self.relation)
        directory = self.output / "fixture"
        data = json.loads((directory / "index.json").read_text())
        records = {r["name"]: r for r in data["records"]}
        field = records["Owner"]["fields"][0]
        self.assertEqual(field["target"], records["Bag"]["id"])
        self.assertIsNone(records["Bag"]["fields"][0]["target"])
        annotation = data["annotations"][0]
        self.assertEqual(annotation["owner"], records["Owner"]["id"])
        self.assertEqual(annotation["field"], field["id"])
        self.assertEqual(annotation["target"], records["Item"]["id"])
        source = json.loads(
            gzip.decompress((directory / data["sources"]["insert.c"]).read_bytes())
        )
        self.assertEqual(source[1], annotation["evidence"][0]["text"])
        # Omitting annotations on a new extraction clears them, never reuses old facts.
        extract(self.config)
        self.assertNotIn(
            "annotations", json.loads((directory / "index.json").read_text())
        )

    def test_invalid_annotations_fail_before_touching_existing_output(self):
        self.generate(self.relation)
        before = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        mutations = [
            lambda a: a["owner"].update(file="other.h"),
            lambda a: a.update(field="missing"),
            lambda a: a["target"].update(name="Missing"),
            lambda a: a.update(evidence=[]),
            lambda a: a["evidence"][0].update(text="stale"),
            lambda a: a["evidence"][0].update(line=999),
            lambda a: a["evidence"][0].update(file="../outside.c"),
            lambda a: a["evidence"][0].update(line=True),
        ]
        for mutate in mutations:
            relation = copy.deepcopy(self.relation)
            mutate(relation)
            with self.subTest(relation=relation), self.assertRaises(ValueError):
                self.generate(relation)
            self.assertEqual(
                before,
                {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()},
            )

    def test_stale_evidence_is_rejected_before_parsing_types(self):
        relation = copy.deepcopy(self.relation)
        relation["evidence"][0]["text"] = "outdated source"
        with (
            patch(
                "tools.indexer.declarations.Extractor",
                side_effect=AssertionError("parser ran"),
            ),
            self.assertRaisesRegex(ValueError, "Stale annotation evidence"),
        ):
            self.generate(relation)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
