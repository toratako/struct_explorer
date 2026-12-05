"""Detect drift between Linux facts, their source evidence and the shipped snapshot."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path

from tools.indexer.annotations import resolve_annotations

ROOT = Path(__file__).parents[3]


def read_snapshot(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


class LinuxAnnotationTests(unittest.TestCase):
    def test_profile_annotations_resolve_against_bundled_sources(self):
        profile = ROOT / "tools/indexer/profiles/linux-x86.json"
        annotations = profile.parent / json.loads(profile.read_text())["annotations"]
        directory = ROOT / "public/data"
        manifest = json.loads((directory / "manifest.json").read_text())
        entry = next(v for v in manifest["datasets"] if v["id"] == "linux-x86")
        index = directory / entry["path"]
        data = read_snapshot(index)
        # Only load the evidence files named by this pack, never the full dataset's sources.
        facts = json.loads(annotations.read_text())
        files = {e["file"] for r in facts["relations"] for e in r["evidence"]}
        sources = {
            file: read_snapshot(index.parent / data["sources"][file]) for file in files
        }
        with tempfile.TemporaryDirectory() as root:
            resolved = resolve_annotations(
                annotations, data["records"], Path(root), sources
            )
        self.assertEqual(resolved, data["annotations"])
        records = {r["id"]: r for r in data["records"]}
        for relation in resolved:
            field = next(
                f
                for f in records[relation["owner"]]["fields"]
                if f["id"] == relation["field"]
            )
            self.assertIn(records[field["target"]]["name"], ("xarray", "list_head"))
            self.assertNotEqual(field["target"], relation["target"])


if __name__ == "__main__":
    unittest.main()
