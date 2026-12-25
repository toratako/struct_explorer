"""Native traversal must keep local types, scope boundaries and field references."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.indexer.ast_walk import library
from tools.indexer.build import ParseTask, parse_command
from tools.indexer.compilation import CompileCommand


class NativeWalkTests(unittest.TestCase):
    def test_native_and_python_visitors_produce_the_same_types_and_references(self):
        if library() is None:
            self.skipTest("Native traversal needs Linux, cc and clang-c headers")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            root.mkdir()
            (root.parent / "external.h").write_text("struct Foreign { int value; };\n")
            source = root / "main.cpp"
            source.write_text(
                '#include "../external.h"\n'
                "struct Node { int value; };\n"
                "int read(Node* p) {\n"
                "  struct Local { Node* node; }; Local local{p};\n"
                "  auto captured = [p] { return p->value; };\n"
                "  return local.node->value + captured();\n"
                "}\n"
            )
            task = ParseTask(
                root,
                CompileCommand(source, root, ("-std=c++17",), "clang++"),
                True,
                None,
                "native-visitor-check",
                None,
            )
            with patch("tools.indexer.ast_walk.library", return_value=None):
                python = parse_command(task)
            native = parse_command(task)
            self.assertEqual(native["errors"], [])
            self.assertEqual(native, python)
            records = {r["name"]: r for r in native["records"]}
            self.assertNotIn("Foreign", records)
            self.assertEqual(
                records["Local"]["fields"][0]["target"], records["Node"]["id"]
            )
            node_field = records["Node"]["fields"][0]["id"]
            self.assertEqual(
                {r["line"] for r in native["references"][node_field]}, {5, 6}
            )
            closures = [r for r in native["records"] if r["kind"] == "class"]
            self.assertTrue(
                any(
                    f["target"] == records["Node"]["id"]
                    for r in closures
                    for f in r["fields"]
                )
            )


if __name__ == "__main__":
    unittest.main()
