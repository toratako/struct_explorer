"""Keep generator commands and real inputs when removing library-only ordering."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.indexer.prepare_webkit import generator_manifest


@unittest.skipUnless(
    shutil.which("ninja"), "Ninja is required for this build-graph check"
)
class WebKitPreparationTests(unittest.TestCase):
    def test_text_generator_keeps_its_command_and_explicit_dependencies(self):
        with tempfile.TemporaryDirectory() as temporary:
            build = Path(temporary)
            (build / "input.h").write_text("struct Payload { int count; };\n")
            (build / "generate-api-header.py").write_text(
                "import pathlib, sys\n"
                "pathlib.Path(sys.argv[2]).write_text(pathlib.Path(sys.argv[1]).read_text())\n"
            )
            original = (
                "rule broken_link\n  command = false\n"
                "rule CUSTOM_COMMAND\n"
                "  command = python3 generate-api-header.py $in $out\n"
                "build Source/WebCore/WebCore: broken_link\n"
                "build lib/libjavascriptcoregtk-6.0.so: broken_link\n"
                "build lib/libPAL.a: broken_link\n"
                "build generated.h: CUSTOM_COMMAND input.h || Source/WebCore/WebCore lib/libjavascriptcoregtk-6.0.so lib/libPAL.a\n"
                "build required.h: CUSTOM_COMMAND Source/WebCore/WebCore || Source/WebCore/WebCore\n"
                "build required-jsc.h: CUSTOM_COMMAND lib/libjavascriptcoregtk-6.0.so || lib/libjavascriptcoregtk-6.0.so\n"
                "build required-pal.h: CUSTOM_COMMAND lib/libPAL.a || lib/libPAL.a\n"
            )
            (build / "build.ninja").write_text(original)

            def run(*arguments):
                return subprocess.run(
                    ["ninja", *arguments], cwd=build, capture_output=True, text=True
                )

            commands = json.loads(run("-t", "compdb", "CUSTOM_COMMAND").stdout)
            self.assertNotEqual(run("generated.h").returncode, 0)
            derived = build / "generators.ninja"
            derived.write_text(generator_manifest(original, commands, build))
            self.assertEqual(
                json.loads(
                    run("-f", derived.name, "-t", "compdb", "CUSTOM_COMMAND").stdout
                ),
                commands,
            )
            result = run("-f", derived.name, "generated.h")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                (build / "generated.h").read_text(), (build / "input.h").read_text()
            )
            self.assertNotEqual(run("-f", derived.name, "required.h").returncode, 0)
            self.assertFalse((build / "required.h").exists())
            self.assertNotEqual(run("-f", derived.name, "required-jsc.h").returncode, 0)
            self.assertFalse((build / "required-jsc.h").exists())
            self.assertNotEqual(run("-f", derived.name, "required-pal.h").returncode, 0)
            self.assertFalse((build / "required-pal.h").exists())


if __name__ == "__main__":
    unittest.main()
