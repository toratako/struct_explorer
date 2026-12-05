"""Intel table import and registration with the dataset indexer."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from plugins.tdx.abi import read_abi
from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract


class AbiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.archive = self.directory / "abi.zip"

    def write_archive(self, tables):
        with zipfile.ZipFile(self.archive, "w") as archive:
            for scope, table in tables.items():
                archive.writestr(f"JSON/{scope}.json", json.dumps(table))

    def test_reads_requested_tables_with_scope_version_and_source(self):
        self.write_archive(
            {
                "objects": {
                    "Header": {"Version": "2.0"},
                    "Fields": [{"Field Name": "VALUE", "Description": ["A value"]}],
                },
                "threads": {
                    "Header": {"Version": "1.5"},
                    "Fields": [{"Field Name": "STATE"}],
                },
                "unused": {"Fields": None},
            }
        )
        self.assertEqual(
            read_abi(self.archive, ["objects", "threads"]),
            {
                "archive": "abi.zip",
                "fields": [
                    {
                        "Field Name": "VALUE",
                        "Description": ["A value"],
                        "scope": "objects",
                        "version": "2.0",
                    },
                    {"Field Name": "STATE", "scope": "threads", "version": "1.5"},
                ],
            },
        )

    def test_rejects_missing_or_invalid_tables(self):
        for tables in [
            {},
            {"objects": {}},
            {"objects": {"Header": {"Version": "2.0"}, "Fields": None}},
            {"objects": {"Header": {"Version": "2.0"}, "Fields": [{"Field Name": 42}]}},
        ]:
            with self.subTest(tables=tables):
                self.write_archive(tables)
                with self.assertRaisesRegex(
                    ValueError, "Invalid ABI table JSON/objects.json"
                ):
                    read_abi(self.archive, ["objects"])

    def test_indexer_registers_abi_for_the_selected_dataset(self):
        self.write_archive(
            {
                "objects": {
                    "Header": {"Version": "2.0"},
                    "Fields": [{"Field Name": "VALUE"}],
                }
            }
        )
        output = self.directory / "output"
        extract(
            resolve_config(
                {
                    "source": str(Path(__file__).parents[3] / "tests/fixtures/sample"),
                    "output": str(output),
                    "id": "sample",
                    "label": "Sample",
                    "headers": ["types.h"],
                    "include_dirs": ["."],
                    "abi": str(self.archive),
                    "abi_scopes": ["objects"],
                }
            )
        )
        manifest = json.loads((output / "manifest.json").read_text())
        entry = manifest["datasets"][0]
        table_path = output / Path(entry["path"]).parent / entry["plugins"]["tdx-abi"]
        self.assertEqual(json.loads(table_path.read_text())["archive"], "abi.zip")
        self.assertNotIn("abi", manifest)


if __name__ == "__main__":
    unittest.main()
