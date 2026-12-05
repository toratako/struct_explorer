"""Firefox editor header entries must not replace native declaration contexts."""

import json
import tempfile
import unittest
from pathlib import Path

from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract
from tools.indexer.prepare_firefox import prepare


class FirefoxPreparationTests(unittest.TestCase):
    def test_native_context_and_unused_headers_survive_editor_entry_removal(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            build = source / "build"
            build.mkdir()
            (source / "alpha").mkdir()
            (source / "beta").mkdir()
            (source / "alpha/shared.h").write_text(
                "struct Shared { char bytes[WIDTH]; };\n"
            )
            (source / "alpha/unused.h").write_text(
                '#include "shared.h"\nstruct Unused { struct Shared *value; char bytes[WIDTH]; };\n'
            )
            (source / "alpha/main.cpp").write_text('#include "shared.h"\n')
            (source / "alpha/extra.cpp").write_text("struct Extra { int value; };\n")
            (source / "beta/main.cpp").write_text("struct Other { int value; };\n")
            (build / "Unified_0.cpp").write_text('#include "../beta/main.cpp"\n')
            (build / "Unified_1.cpp").write_text(
                '#include "../alpha/main.cpp"\n#include "../alpha/extra.cpp"\n'
            )
            commands = []
            for file, input_file, width in (
                ("beta/main.cpp", "build/Unified_0.cpp", 3),
                ("alpha/main.cpp", "build/Unified_1.cpp", 7),
                ("alpha/extra.cpp", "build/Unified_1.cpp", 7),
                ("alpha/shared.h", "alpha/shared.h", 2),
                ("alpha/unused.h", "alpha/unused.h", 2),
            ):
                commands.append(
                    {
                        "file": str(source / file),
                        "directory": str(source),
                        "arguments": [
                            "clang++",
                            f"-DWIDTH={width}",
                            "-c",
                            input_file,
                            "-Wno-unused-variable",
                        ],
                    }
                )
            # A production source can also be compiled by a separate test target.
            # Its test-only defines must not introduce another production layout.
            (build / "gtest").mkdir()
            commands.append(
                {
                    "file": str(source / "alpha/main.cpp"),
                    "directory": str(build / "gtest"),
                    "arguments": [
                        "clang++",
                        "-DWIDTH=2",
                        "-c",
                        str(source / "alpha/main.cpp"),
                    ],
                }
            )
            commands.append(
                {
                    "file": str(source / "alpha/unused.h"),
                    "directory": str(build / "gtest"),
                    "arguments": [
                        "clang++",
                        "-DWIDTH=13",
                        "-c",
                        str(source / "alpha/unused.h"),
                    ],
                }
            )
            (build / "compile_commands.json").write_text(json.dumps(commands))
            profile = source / "profile.json"
            config = {
                "id": "firefox-fixture",
                "label": "Firefox fixture",
                "compilation_database": "build/compile_commands.struct-explorer.json",
                "header_globs": ["alpha/*.h"],
                "reference_globs": ["alpha/main.cpp", "build/Unified_1.cpp"],
            }
            profile.write_text(json.dumps(config))
            prepare(source, build, profile)
            output = source / "output"
            extract(
                resolve_config(
                    {"source": str(source), "output": str(output), "jobs": 1},
                    config,
                    source,
                )
            )
            snapshot = json.loads((output / "firefox-fixture/index.json").read_text())
            shared = [r for r in snapshot["records"] if r["name"] == "Shared"]
            self.assertEqual([r["size"] for r in shared], [7])
            unused = next(r for r in snapshot["records"] if r["name"] == "Unused")
            self.assertEqual(unused["fields"][0]["target"], shared[0]["id"])
            self.assertEqual(unused["fields"][1]["size"], 7)
            self.assertIn("Extra", {r["name"] for r in snapshot["records"]})
            # Reject stale profile coverage before overwriting a valid DB.
            config["header_globs"] = ["alpha/shared.h"]
            profile.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, "unused.h"):
                prepare(source, build, profile)
            config["header_globs"] = ["alpha/*.h"]
            config["reference_globs"] = ["alpha/main.cpp"]
            profile.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, "Reference scope"):
                prepare(source, build, profile)
            config["reference_globs"] = ["alpha/main.cpp", "build/Unified_1.cpp"]
            profile.write_text(json.dumps(config))
            prepare(source, build, profile, ["alpha/unused.h"])
            extract(
                resolve_config(
                    {"source": str(source), "output": str(output), "jobs": 1},
                    config,
                    source,
                )
            )
            snapshot = json.loads((output / "firefox-fixture/index.json").read_text())
            unused_records = [r for r in snapshot["records"] if r["name"] == "Unused"]
            self.assertEqual(len(unused_records), 1)
            unused = unused_records[0]
            self.assertEqual(unused["fields"][1]["size"], 2)
            target = next(
                r
                for r in snapshot["records"]
                if r["id"] == unused["fields"][0]["target"]
            )
            self.assertEqual(target["size"], 2)
            config["exclude_globs"] = ["build/Unified_1.cpp"]
            profile.write_text(json.dumps(config))
            with self.assertRaisesRegex(
                ValueError, "Own source.*excluded unified input"
            ):
                prepare(source, build, profile)


if __name__ == "__main__":
    unittest.main()
