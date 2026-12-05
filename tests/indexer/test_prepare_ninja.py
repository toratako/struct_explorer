"""Source preparation must retain required headers and reject skipped own code."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("ninja"), "Ninja is required for generator checks")
class NinjaPreparationTests(unittest.TestCase):
    def test_skipped_dependency_source_does_not_skip_real_header_inputs(self):
        helper = (
            Path(__file__).resolve().parents[2]
            / "tools/indexer/prepare_ninja_sources.py"
        )
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            build = source / "build"
            build.mkdir()
            (source / "app").mkdir()
            (source / "app/main.cpp").write_text('#include "dependency.h"\n')
            (build / "generate.py").write_text(
                "import pathlib\npathlib.Path('dependency.h').write_text('struct Dep { int value; };\\n')\n"
            )
            profile = source / "profile.json"
            profile.write_text(json.dumps({"source_globs": ["app/**"]}))
            (build / "compile_commands.json").write_text(
                json.dumps(
                    [
                        {
                            "directory": str(build),
                            "file": str(source / "app/main.cpp"),
                            "arguments": [
                                "c++",
                                "-c",
                                str(source / "app/main.cpp"),
                                "-o",
                                "own.o",
                            ],
                        }
                    ]
                )
            )
            prefix = "rule broken\n  command = false\nrule CUSTOM_COMMAND\n  command = python3 generate.py\n"
            suffix = "build own.o: broken ../app/main.cpp || dependency.cc dependency.h\nbuild all: phony own.o\n"
            (build / "build.ninja").write_text(
                prefix
                + "build dependency.cc: broken\nbuild dependency.h: CUSTOM_COMMAND\n"
                + suffix
            )
            argv = [
                sys.executable,
                str(helper),
                str(build),
                "--source",
                str(source),
                "--profile",
                str(profile),
            ]
            result = subprocess.run(
                [*argv, "--skip-source", "dependency.cc"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                (build / "dependency.h").read_text(), "struct Dep { int value; };\n"
            )
            self.assertFalse((build / "dependency.cc").exists())
            (build / "build.ninja").write_text(
                prefix
                + "build dependency.cc: broken\nbuild dependency.h: CUSTOM_COMMAND dependency.cc\n"
                + suffix
            )
            self.assertNotEqual(
                subprocess.run(
                    [*argv, "--skip-source", "dependency.cc"], capture_output=True
                ).returncode,
                0,
            )
            self.assertNotEqual(
                subprocess.run(
                    [*argv, "--skip-source", "../app/generated.cc"], capture_output=True
                ).returncode,
                0,
            )


if __name__ == "__main__":
    unittest.main()
