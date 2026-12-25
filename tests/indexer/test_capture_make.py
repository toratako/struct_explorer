"""Protect actual Make flags and source selection when recording commands."""

import tempfile
import unittest
from pathlib import Path

from tools.indexer.capture_make import NoCompilerCommands, parse_log
from tools.indexer.capture_objects import completed_commands


class CaptureMakeTests(unittest.TestCase):
    def test_completed_object_capture_preserves_vpath_and_literal_source_branch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "src"
            build = root / "build"
            source.mkdir()
            build.mkdir()
            (source / "a.c").write_text("struct Value { int count; };\n")
            (build / "a.o").touch()
            (build / "Makefile").write_text(
                "VPATH = ../src\n"
                "a.o: a.c\n"
                "\tif [ -r a.c ]; then cc -DLOCAL -c a.c -o a.o; "
                "else cc -DFROM_SOURCE -c $< -o a.o; fi\n"
            )
            commands = completed_commands(build)
            self.assertEqual(len(commands), 1)
            self.assertEqual(commands[0]["file"], str(source / "a.c"))
            self.assertIn("-DFROM_SOURCE", commands[0]["arguments"])
            self.assertNotIn("-DLOCAL", commands[0]["arguments"])
            # Libtool's root .o is a by-product, whose implicit Make rule may
            # omit target-specific defines from the real .lo recipe.
            (build / "a.lo").touch()
            with (build / "Makefile").open("a") as makefile:
                makefile.write("a.lo: a.c\n\tcc -DLIBTOOL -c $< -o a.lo\n")
            commands = completed_commands(build)
            self.assertEqual(len(commands), 1)
            self.assertIn("-DLIBTOOL", commands[0]["arguments"])

    def test_automake_source_fallback_and_quoted_definitions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "a.c").touch()
            log = (
                "echo ' CC a.o'; /bin/sh ./libtool --mode=compile gcc "
                "'-DPACKAGE_STRING=\"example 1.0\"' -prefer-non-pic -c "
                "`test -f 'a.c' || echo '../src/'`a.c -o a.o\n"
                "./libtool --mode=compile gcc -prefer-pic -c "
                "`test -f 'b.c' || echo '../src/'`b.c -o b.o\n"
                "gcc -c `test -f c.c || echo ../src/`c.c -o c.o\n"
            )
            commands = parse_log(log, root)
            self.assertEqual(
                [c["file"] for c in commands],
                [
                    str(root / "a.c"),
                    str((root / "../src/b.c").resolve()),
                    str((root / "../src/c.c").resolve()),
                ],
            )
            self.assertIn('-DPACKAGE_STRING="example 1.0"', commands[0]["arguments"])
            self.assertFalse(
                any("`" in arg for c in commands for arg in c["arguments"])
            )
            self.assertFalse(
                any(
                    arg.startswith("-prefer-")
                    for c in commands
                    for arg in c["arguments"]
                )
            )

    def test_multi_source_invocation_and_recursive_make_directories(self):
        root = Path("/project")
        log = (
            "make[1]: Entering directory '/project/lib'\n"
            "cc -DFEATURE=1 a.c b.c -o app\n"
            "make[1]: Leaving directory '/project/lib'\n"
            "cc -c main.c -o main.o\n"
        )
        commands = parse_log(log, root)
        self.assertEqual(
            [c["file"] for c in commands],
            ["/project/lib/a.c", "/project/lib/b.c", "/project/main.c"],
        )
        self.assertNotIn("b.c", commands[0]["arguments"])
        self.assertIn("-DFEATURE=1", commands[1]["arguments"])
        self.assertEqual(commands[2]["directory"], "/project")

    def test_log_without_compiler_commands_is_distinguishable_from_bad_commands(self):
        with self.assertRaises(NoCompilerCommands):
            parse_log("make: Nothing to be done for 'all'.\n", Path("/project"))

    def test_unknown_substitution_is_rejected_without_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "executed"
            with self.assertRaisesRegex(ValueError, "unresolved"):
                parse_log(f"cc $(touch {marker}) -c a.c -o a.o", Path(temporary))
            self.assertFalse(marker.exists())
