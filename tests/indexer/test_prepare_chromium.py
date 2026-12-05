"""Qt SDK relocation preserves the real ABI without collecting SDK internals."""

import json
import tempfile
import unittest
from pathlib import Path

from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract
from tools.indexer.prepare_chromium import prepare


class ChromiumPreparationTests(unittest.TestCase):
    def test_unused_header_uses_its_native_defines_and_prerequisites(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "source"
            build = source / "build"
            build.mkdir(parents=True)
            (source / "main.c").write_text("struct Main { int value; };\n")
            (build / "gen").mkdir()
            (build / "gen/prerequisite.h").write_text(
                "struct Prerequisite { int value; };\n"
            )
            (source / "private.h").write_text(
                "struct Private { Prerequisite p; char bytes[WIDTH]; };\n"
            )
            (source / "private.cpp").write_text(
                '#include "prerequisite.h"\n#include "private.h"\n'
            )
            main = {
                "file": "main.c",
                "directory": str(source),
                "arguments": ["cc", "-std=c11", "-DWIDTH=1", "-c", "main.c"],
            }
            private = {
                "file": "private.cpp",
                "directory": str(source),
                "arguments": [
                    "c++",
                    "-std=c++17",
                    "-DWIDTH=9",
                    "-Ibuild/gen",
                    "-c",
                    "private.cpp",
                ],
            }
            (build / "compile_commands.chrome.json").write_text(json.dumps([main]))
            (build / "compile_commands.json").write_text(json.dumps([main, private]))
            prepare(
                source,
                build,
                base / "sdks",
                {"private.h": ("private.cpp", ("prerequisite.h",))},
            )
            extract(
                resolve_config(
                    {
                        "source": str(source),
                        "output": str(base / "output"),
                        "id": "headers",
                        "label": "Headers",
                        "compilation_database": str(
                            build / "compile_commands.indexer.json"
                        ),
                    }
                )
            )
            data = json.loads((base / "output/headers/index.json").read_text())
            records = {r["name"]: r for r in data["records"]}
            self.assertEqual(records["Main"]["size"], 4)
            self.assertEqual(records["Private"]["size"], 16)
            self.assertEqual(records["Private"]["fields"][1]["sizeBits"], 72)
            self.assertEqual(
                records["Private"]["fields"][0]["target"], records["Prerequisite"]["id"]
            )
            self.assertEqual(records["Private"]["location"]["file"], "private.h")

    def test_external_qt_sdk_keeps_layout_and_tracks_header_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "source"
            build = source / "out"
            sdk = source / "sdk"
            include = sdk / "usr/include"
            include.mkdir(parents=True)
            build.mkdir()
            qt = source / "ui/qt"
            qt.mkdir(parents=True)
            file = qt / "qt_shim.cc"
            file.write_text("#include <sdk.h>\nstruct Owner { External value; };\n")
            sdk_header = include / "sdk.h"
            prefix = (
                "template<class> struct Traits;\n"
                "#define DECL template<class R, class C> "
                "struct Traits<R(C::*)()> { int a; }; "
                "template<class R, class C> "
                "struct Traits<R(C::*)() const> { char a; };\n"
                "DECL\n"
            )
            sdk_header.write_text(prefix + "struct External { int value; };\n")
            command = {
                "file": str(file),
                "directory": str(build),
                "arguments": [
                    "clang++",
                    "-std=c++17",
                    "--sysroot=../sdk",
                    "-isystem../sdk/usr/include",
                    "-c",
                    str(file),
                    "-o",
                    "qt.o",
                ],
            }
            raw = build / "compile_commands.chrome.json"
            raw.write_text(json.dumps([command]))
            profile = {
                "id": "qt",
                "label": "Qt fixture",
                "source_globs": ["ui/**"],
                "compilation_database": str(raw),
            }

            def run(database):
                config = resolve_config(
                    {"source": str(source), "output": str(base / "output")},
                    {**profile, "compilation_database": str(database)},
                    base,
                )
                extract(config)
                return json.loads((base / "output/qt/index.json").read_text())

            prepare(source, build, base / "sdks")
            database = build / "compile_commands.indexer.json"
            records = run(database)["records"]
            self.assertEqual([r["name"] for r in records], ["Owner"])
            self.assertEqual(records[0]["size"], 4)
            self.assertIsNone(records[0]["fields"][0]["target"])
            self.assertEqual(records[0]["location"]["file"], "ui/qt/qt_shim.cc")
            # Re-preparation must not keep a stale ABI after an SDK update.
            sdk_header.write_text(prefix + "struct External { char value[9]; };\n")
            prepare(source, build, base / "sdks")
            self.assertEqual(run(database)["records"][0]["size"], 9)


if __name__ == "__main__":
    unittest.main()
