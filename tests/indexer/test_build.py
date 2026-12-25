"""Build-wide extraction must keep per-file flags, variants, and private types."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.indexer.build import BuildAnalysisError
from tools.indexer.capture_ninja import select_commands
from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract


class BuildTests(unittest.TestCase):
    def test_cross_file_macros_keep_specializations_and_resolve_instantiations(self):
        (self.include / "macros.hpp").write_text(
            "namespace N { template<class T> struct Value { T value; }; }\n"
            "#define SPECIAL(T) namespace N { template<> struct Value<T> { int special; }; }\n"
            "#define EMPTY(T) namespace N { template<> struct Value<T> {}; }\n"
            "#define INSTANCE(T) extern template struct N::Value<T>;\n"
            "#define WRAP(T) SPECIAL(T)\n"
        )
        (self.include / "instances.inc").write_text(
            "WRAP(char)\nEMPTY(short)\nINSTANCE(long)\n"
        )
        self.add(
            "macros.cpp",
            '#include "macros.hpp"\n#include "instances.inc"\n'
            "N::Value<char> full;\nN::Value<int> implicit;\nN::Value<short> empty;\n",
            ["c++", "-std=c++17", "-I../include"],
        )
        from tools.indexer.declarations import Extractor

        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        with patch.object(
            Extractor, "collect", side_effect=AssertionError("cache missed")
        ):
            self.run_build(cache_dir=cache)
        records = {r["name"]: r for r in self.snapshot()["records"]}
        for name, file, line in [
            ("Value<char>", "include/instances.inc", 1),
            ("Value<short>", "include/instances.inc", 2),
            ("Value<int>", "include/macros.hpp", 1),
            ("Value<long>", "include/macros.hpp", 1),
        ]:
            self.assertEqual(
                records[name]["location"], {"file": file, "line": line, "endLine": line}
            )
        self.assertEqual(records["Value<char>"]["fields"][0]["name"], "special")
        self.assertEqual(records["Value<short>"]["fields"], [])

    def test_nested_template_sources_follow_the_original_definition(self):
        from tools.indexer.declarations import Extractor

        (self.include / "cross-forward.hpp").write_text(
            "\n" * 19
            + "template<class T> struct Cross;\nstruct Holder { Cross<int>* link; };\n"
        )
        self.add(
            "cross.cpp",
            '#include "cross-forward.hpp"\n'
            "template<class T> struct Cross {\n T member;\n};\nCross<int> object;\n",
            ["c++", "-std=c++17", "-I../include"],
        )
        self.add(
            "nested.cpp",
            "struct Base { int inherited; }; template<class E> struct Outer {\n"
            " template<class T, int N> struct Inner : Base {\n"
            "  T bits;\n };\n"
            " template<class T> struct Empty {\n };\n"
            " Inner<unsigned char, 4> value;\n Empty<int> empty;\n};\n"
            "Outer<int> object;\n"
            "template<> struct Outer<char> { int distinct; };\n"
            "Outer<char> specialized;\n",
            ["c++", "-std=c++17"],
        )
        self.run_build()
        fresh = self.snapshot()["records"]
        for tag, line, end in [("Inner", 2, 4), ("Empty", 5, 6)]:
            records = [r for r in fresh if r["tag"] == tag]
            self.assertGreaterEqual(len(records), 2)
            for record in records:
                self.assertEqual(
                    record["location"],
                    {"file": "nested.cpp", "line": line, "endLine": end},
                )
        specialized = next(r for r in fresh if r["name"] == "Outer<char>")
        self.assertEqual(specialized["location"]["line"], 11)
        self.assertEqual(specialized["fields"][0]["name"], "distinct")
        cross = next(r for r in fresh if r["name"] == "Cross<int>")
        self.assertEqual(
            cross["location"], {"file": "cross.cpp", "line": 2, "endLine": 4}
        )

        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        with patch.object(
            Extractor, "collect", side_effect=AssertionError("cache missed")
        ):
            self.run_build(cache_dir=cache)
        self.assertEqual(self.snapshot()["records"], fresh)

    def test_nested_lambda_capture_sources_do_not_end_at_the_outer_declaration(self):
        from tools.indexer.declarations import Extractor

        self.add(
            "capture.cpp",
            "struct Value { int number; };\nvoid run() {\n"
            " auto outer = [value=Value{1}]() mutable {\n"
            "  auto inner = [&value]() { return value.number; };\n"
            "  return inner();\n };\n outer();\n}\n",
            ["c++", "-std=c++17"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        with patch.object(
            Extractor, "collect", side_effect=AssertionError("cache missed")
        ):
            self.run_build(cache_dir=cache)
        inner = next(
            r
            for r in self.snapshot()["records"]
            if r["anonymous"]
            and r["location"]["file"] == "capture.cpp"
            and r["location"]["line"] == 4
        )
        self.assertEqual(
            inner["fields"][0]["location"],
            {"file": "capture.cpp", "line": 4, "endLine": 4},
        )

    def test_template_locations_use_definitions_and_preserve_specializations(self):
        from tools.indexer.declarations import Extractor

        (self.include / "forward.hpp").write_text("template<class T> struct Defined;\n")
        self.add(
            "locations.cpp",
            '#include "forward.hpp"\n'
            "template<class T> struct Defined { T value; };\n"
            "template struct Defined<int>;\n"
            "extern template struct Defined<long>;\n"
            "template /* explicit */ < /* empty */ > struct Defined<char> { char specialized[3]; };\n"
            "template<class T> struct Defined<T*> { T* pointer; };\n"
            "Defined<int*> partial;\n"
            "template<class T> struct Empty {};\n"
            "extern template struct Empty<int>;\n"
            "template<int N> struct NumberedEmpty {};\n"
            "template struct NumberedEmpty<int{1}>;\n"
            "#define EMIT_EMPTY(T) template struct Empty<T>;\n"
            "EMIT_EMPTY(short)\n",
            ["c++", "-std=c++17", "-I../include"],
        )
        self.add(
            "empty.cpp",
            "template<class T> struct Forward;\n"
            "template<class T> struct Forward {};\n"
            "Forward<int> empty;\n",
            ["c++", "-std=c++17"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        with patch.object(
            Extractor, "collect", side_effect=AssertionError("cache missed")
        ):
            self.run_build(cache_dir=cache)
        records = {r["name"]: r for r in self.snapshot()["records"]}
        for name, line in [
            ("Defined<int>", 2),
            ("Defined<long>", 2),
            ("Defined<char>", 5),
            ("Defined<int *>", 6),
            ("Empty<int>", 8),
            ("Empty<short>", 8),
        ]:
            self.assertEqual(
                records[name]["location"],
                {"file": "locations.cpp", "line": line, "endLine": line},
            )
        self.assertEqual(records["Defined<char>"]["fields"][0]["name"], "specialized")
        self.assertEqual(records["Defined<int *>"]["fields"][0]["name"], "pointer")
        numbered = next(
            r
            for r in records.values()
            if r["tag"] == "NumberedEmpty" and r["size"] is not None
        )
        self.assertEqual(
            numbered["location"],
            {"file": "locations.cpp", "line": 10, "endLine": 10},
        )
        self.assertEqual(
            records["Forward<int>"]["location"],
            {"file": "empty.cpp", "line": 2, "endLine": 2},
        )

    def test_comments_preserve_urls_and_slashes_in_fresh_and_cached_records(self):
        from tools.indexer.declarations import Extractor
        from tools.indexer.source_metadata import clean_comment

        self.assertEqual(
            clean_comment("/** First. */ // See https://example.org/more.").split(),
            ["First.", "See", "https://example.org/more."],
        )

        self.add(
            "comments.c",
            "/** See https://example.org/type. */\n"
            "struct Documented {\n"
            "/// See file://host/path and expression x // y.\n"
            "int value;\n"
            "int other; ///< See https://example.org/field.\n"
            "};\n"
            "enum Choice {\n"
            "/** See https://example.org/value. */\n"
            "ONE = 1\n};\n",
            ["cc"],
        )
        self.add(
            "crlf.c",
            "struct WindowsComment {\r\n"
            "/** See https://example.org/windows.\r\n * Keep this second line. */\r\n"
            "int value;\r\n};\r\n",
            ["cc"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        with patch.object(
            Extractor, "collect", side_effect=AssertionError("cache missed")
        ):
            self.run_build(cache_dir=cache)
        cached = self.snapshot()["records"]
        self.run_build()
        self.assertEqual(cached, self.snapshot()["records"])
        records = {r["name"]: r for r in cached}
        self.assertEqual(
            records["Documented"]["comment"], "See https://example.org/type."
        )
        self.assertEqual(
            [f["comment"] for f in records["Documented"]["fields"]],
            [
                "See file://host/path and expression x // y.",
                "See https://example.org/field.",
            ],
        )
        self.assertEqual(
            records["Choice"]["values"][0]["comment"], "See https://example.org/value."
        )
        self.assertEqual(
            records["WindowsComment"]["fields"][0]["comment"].splitlines(),
            ["See https://example.org/windows.", "Keep this second line."],
        )

    def test_definition_metadata_handles_digit_separators_and_same_line_tags(self):
        self.add(
            "metadata.cpp",
            "constexpr int x=1'000;\n"
            "/** Correct documentation. */\nstruct Numbered { int value; };\n"
            "using Auxiliary = Numbered;\n"
            "constexpr int y=2'000;\n"
            "/** First. */ struct Same { int a; }; namespace N { /** Second. */ struct Same { long b; }; }\n",
            ["c++", "-std=c++17"],
        )
        self.run_build()
        records = self.snapshot()["records"]
        numbered = next(r for r in records if r["tag"] == "Numbered")
        self.assertEqual(numbered["name"], "Numbered")
        self.assertEqual(numbered["comment"], "Correct documentation.")
        self.assertEqual(
            {r["size"]: r["comment"] for r in records if r["tag"] == "Same"},
            {4: "First.", 8: "Second."},
        )

    def test_external_types_do_not_resolve_to_unrelated_owned_tags_from_cache(self):
        from tools.indexer.declarations import Extractor

        external = Path(self.temp.name) / "external.h"
        external.write_text("struct Collision { int external; };\n")
        self.add(
            "external.c",
            f'#include "{external}"\n'
            "struct ExternalOwner { struct Collision embedded; struct Collision *pointer; };\n",
            ["cc"],
        )
        # Equal layouts are still different declarations. A size check cannot
        # protect against this mistake, especially for pointer fields.
        self.add(
            "owned.c",
            "struct Collision { int owned; };\n"
            "struct OwnedOwner { struct Collision embedded; struct Collision *pointer; };\n",
            ["cc"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        with patch.object(
            Extractor, "collect", side_effect=AssertionError("cache missed")
        ):
            self.run_build(cache_dir=cache)
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertTrue(
            all(f["target"] is None for f in records["ExternalOwner"]["fields"])
        )
        self.assertEqual(
            [f["target"] for f in records["OwnedOwner"]["fields"]],
            [records["Collision"]["id"]] * 2,
        )

    def test_definition_metadata_survives_auxiliary_aliases_redeclarations_and_cache(
        self,
    ):
        from tools.indexer.declarations import Extractor

        (self.include / "forward.h").write_text(
            "/* Unrelated queue documentation. */\nstruct Process;\n"
        )
        self.add(
            "metadata.c",
            '#include "forward.h"\n'
            "struct Process { int pid; };\n"
            "#define GUARD(name, type) typedef type lock_##name##_t;\n"
            "GUARD(process, struct Process)\n"
            "/** The owning queue. */\n"
            "typedef struct Queue { struct Process *process; } QueueType;\n"
            "#define CONTEXT(name) struct name\n"
            "CONTEXT(MutexLike) { int state; };\n"
            "void unrelated_function(void);\n"
            "typedef struct MutexLike helper_mutex_init_t;\n"
            "CONTEXT(Spin) { int state; };\ntypedef struct Spin spin_t;\n"
            "GUARD(spin, struct Spin)\n",
            ["cc", "-I../include"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        with patch.object(
            Extractor, "collect", side_effect=AssertionError("cache missed")
        ):
            self.run_build(cache_dir=cache)
        records = {r["tag"]: r for r in self.snapshot()["records"]}
        self.assertEqual(records["Process"]["name"], "Process")
        self.assertIn("lock_process_t", records["Process"]["aliases"])
        self.assertEqual(records["Process"]["comment"], "")
        self.assertEqual(records["Queue"]["name"], "QueueType")
        self.assertEqual(records["Queue"]["comment"], "The owning queue.")
        self.assertEqual(records["MutexLike"]["name"], "MutexLike")
        self.assertEqual(records["Spin"]["name"], "spin_t")
        self.assertEqual(
            records["Queue"]["fields"][0]["target"], records["Process"]["id"]
        )

    def test_definition_metadata_preserves_typedef_macro_and_template_names(self):
        self.add(
            "metadata.cpp",
            "#define EXPORT\n"
            "// A named node.\nclass EXPORT Node { public:\n"
            'const char* text() { return R"doc( } /* not documentation */ )doc"; }\n'
            "int value; };\nusing Auxiliary = Node;\n"
            "/* A public value. */\ntypedef\nstruct Value { int value; }\nValueType;\n"
            "#define DECLARE(name) typedef struct name##_tag { int value; } name;\n"
            "DECLARE(Handle)\n"
            "template<class T> struct Box { T value; };\n"
            "using BoxAlias = Box<int>; BoxAlias box;\n",
            ["c++", "-std=c++17"],
        )
        self.run_build()
        records = self.snapshot()["records"]
        node = next(r for r in records if r["tag"] == "Node")
        self.assertEqual(node["name"], "Node")
        self.assertIn("Auxiliary", node["aliases"])
        self.assertEqual(node["comment"], "A named node.")
        value = next(r for r in records if r["tag"] == "Value")
        self.assertEqual(value["name"], "ValueType")
        self.assertEqual(value["comment"], "A public value.")
        self.assertTrue(any(r["name"] == "Handle" for r in records))
        self.assertTrue(any(r["name"] == "BoxAlias" for r in records))

    def test_external_template_instantiation_is_not_an_owned_definition(self):
        external = Path(self.temp.name) / "external.hpp"
        external.write_text(
            "template<class T> struct External { T value; };\n"
            "template<class T> struct Empty {};\n"
        )
        self.add(
            "instantiation.cpp",
            f'#include "{external}"\n'
            "constexpr int before = 1'000;\n"
            "extern template struct External<int>;\n"
            "template struct External<long>;\n"
            "extern template struct Empty<int>;\n"
            "constexpr int after = 2'000;\n"
            "template<> struct External<char> { int own; };\n"
            "struct Root { External<int>* foreign; External<char> owned; Empty<int> empty; };\n",
            ["c++", "-std=c++17"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertNotIn("External<int>", records)
        self.assertNotIn("External<long>", records)
        self.assertNotIn("Empty<int>", records)
        self.assertEqual(
            records["External<char>"]["location"]["file"], "instantiation.cpp"
        )
        fields = records["Root"]["fields"]
        self.assertIsNone(fields[0]["target"])
        self.assertEqual(fields[1]["target"], records["External<char>"]["id"])
        self.assertIsNone(fields[2]["target"])

    def test_header_symlinks_follow_the_declarations_source_scope(self):
        vendor = self.root / "third_party"
        vendor.mkdir()
        (vendor / "private.h").write_text('#error "Not a standalone project header"\n')
        (self.include / "vendor.h").symlink_to(vendor / "private.h")
        own = self.root / "private"
        own.mkdir()
        (own / "unused.h").write_text("struct UnusedOwn { int value; };\n")
        (self.include / "own.h").symlink_to(own / "unused.h")
        self.run_build(
            source_globs=["*.c", "include/**", "private/**"],
            header_globs=["include/*.h"],
        )
        record = next(r for r in self.snapshot()["records"] if r["name"] == "UnusedOwn")
        self.assertEqual(record["location"]["file"], "private/unused.h")
        self.assertEqual(record["size"], 4)

    def test_fast_cursor_guard_preserves_null_rejection_and_real_declarations(self):
        from tools.indexer.declarations import cx

        if not hasattr(cx.Cursor, "is_null"):
            self.skipTest("These Clang bindings do not use cursor null guards")
        null = cx.conf.lib.clang_getNullCursor()
        self.assertTrue(null.is_null())
        with self.assertRaisesRegex(Exception, "null-cursor"):
            _ = null.spelling
        unit = cx.Index.create().parse(str(self.header))
        declaration = next(
            c for c in unit.cursor.get_children() if c.spelling == "Owner"
        )
        self.assertFalse(declaration.is_null())
        self.assertGreater(declaration.type.get_size(), 0)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "source"
        self.build = self.root / "build"
        self.include = self.root / "include"
        self.build.mkdir(parents=True)
        self.include.mkdir()
        self.output = Path(self.temp.name) / "output"
        self.database = self.build / "compile_commands.json"
        self.commands = []
        self.header = self.include / "model.h"
        self.header.write_text(
            "#pragma once\n"
            "#if WIDE\nstruct Item { long value; };\n"
            "#else\nstruct Item { int value; };\n#endif\n"
            "struct Owner { struct Item *item; };\n"
        )
        for name, wide in (("a", 0), ("b", 1)):
            self.add(
                f"{name}.c",
                '#include "model.h"\n'
                f"long read_{name}(struct Owner *o) {{\n"
                "struct Local { int scratch; }; struct Local l = {0};\n"
                "return o->item->value + l.scratch; }\n",
                ["cc", "-std=c11", f"-DWIDE={wide}", "-I../include"],
            )

    def add(self, name, text, args):
        (self.root / name).write_text(text)
        self.commands.append(
            {
                "directory": str(self.build),
                "file": "../" + name,
                "arguments": [*args, "-c", "../" + name, "-o", name + ".o"],
            }
        )
        self.database.write_text(json.dumps(self.commands))

    def run_build(self, **options):
        return extract(
            resolve_config(
                {
                    "source": str(self.root),
                    "output": str(self.output),
                    "id": "build",
                    "label": "Build",
                    "compilation_database": "build/compile_commands.json",
                    "jobs": 1,
                    **options,
                }
            )
        )

    def snapshot(self):
        return json.loads((self.output / "build/index.json").read_text())

    def test_changed_parser_schema_reparses_cached_declarations(self):
        from tools.indexer import build
        from tools.indexer.declarations import Extractor

        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        expected = self.snapshot()
        collected = []
        collect = Extractor.collect

        def track_collect(extractor, unit):
            collected.append(unit.spelling)
            return collect(extractor, unit)

        with (
            patch.object(build, "PARSER_SCHEMA", build.PARSER_SCHEMA + 1),
            patch.object(Extractor, "collect", track_collect),
        ):
            self.run_build(cache_dir=cache)
        self.assertEqual(len(collected), len(self.commands))
        self.assertEqual(self.snapshot(), expected)

    def test_all_commands_use_their_flags_and_preserve_layout_variants(self):
        report = self.run_build()
        data = self.snapshot()
        items = [r for r in data["records"] if r["name"] == "Item"]
        self.assertEqual(sorted(r["size"] for r in items), [4, 8])
        self.assertEqual(len({r["id"] for r in items}), 2)
        self.assertNotIn("Local", {r["name"] for r in data["records"]})
        owner = next(r for r in data["records"] if r["name"] == "Owner")
        self.assertIsNone(owner["fields"][0]["target"])
        self.assertEqual(
            set(owner["fields"][0]["targetVariants"]), {r["id"] for r in items}
        )
        for item, function in zip(
            sorted(items, key=lambda r: r["size"]), ("read_a", "read_b"), strict=True
        ):
            self.assertEqual(
                [
                    ref["function"]
                    for ref in data["references"][item["fields"][0]["id"]]
                ],
                [function],
            )
        self.assertEqual(report["analysisCoverage"]["parsed"], 2)
        self.assertTrue(report["analysisCoverage"]["complete"])
        self.assertNotIn(str(self.root), json.dumps(data))
        commands = json.loads((self.output / "build/compilation.json").read_text())
        self.assertEqual(len(commands["commands"]), 2)
        self.assertNotIn(str(self.root), json.dumps(commands))

    def test_unselected_build_target_does_not_add_an_inactive_layout(self):
        commands = []
        for original, output in zip(self.commands, ("narrow.o", "wide.o"), strict=True):
            command = {**original, "output": output}
            commands.append(command)
        selected = select_commands(commands, {(self.build / "narrow.o").resolve()})
        self.database.write_text(json.dumps(selected))
        self.run_build()
        records = self.snapshot()["records"]
        item = [r for r in records if r["name"] == "Item"]
        self.assertEqual(len(item), 1)
        self.assertEqual(item[0]["size"], 4)
        owner = next(r for r in records if r["name"] == "Owner")
        self.assertEqual(owner["fields"][0]["target"], item[0]["id"])

    def test_included_implementation_fragment_is_not_counted_as_a_failed_command(self):
        (self.root / "owner.c").write_text(
            'struct Frag { int used; };\n#include "frag.c"\n'
        )
        (self.root / "frag.c").write_text(
            "static int read(struct Frag *f) { return f->used; }\n"
        )
        report = extract(
            resolve_config(
                {
                    "source": str(self.root),
                    "output": str(self.output),
                    "id": "build",
                    "label": "Build",
                    "translation_unit_globs": ["owner.c", "frag.c"],
                    "reference_globs": ["owner.c", "frag.c"],
                    "jobs": 1,
                }
            )
        )
        coverage = report["analysisCoverage"]
        self.assertEqual(report["status"], "ok")
        self.assertEqual((coverage["parsed"], coverage["total"]), (1, 1))
        self.assertEqual(
            coverage["excluded"],
            [{"file": "frag.c", "reason": "included implementation fragment"}],
        )
        self.assertEqual(
            coverage["references"], {"parsed": 1, "total": 1, "skipped": []}
        )
        self.assertEqual(report["references"], 1)
        commands = json.loads((self.output / "build/compilation.json").read_text())
        self.assertEqual([c["file"] for c in commands["commands"]], ["owner.c"])

    def test_source_lines_are_numbered_as_clang_numbers_them(self):
        # str.splitlines() also breaks at these; Clang does not. A lone CR it does.
        self.commands.clear()
        self.add(
            "breaks.c",
            "struct Item { int value; };\r"
            "/* \f \v \x1c \x1d \x1e \x85 \u2028 \u2029 */\n"
            "int get(struct Item *i) {\n"
            "return i->value;\n}\n",
            ["cc"],
        )
        annotations = Path(self.temp.name) / "annotations.json"
        relation = {
            "owner": {"name": "Item", "file": "breaks.c"},
            "field": "value",
            "target": {"name": "Item", "file": "breaks.c"},
            "evidence": [{"file": "breaks.c", "line": 4, "text": "return i->value;"}],
        }
        annotations.write_text(
            json.dumps({"schemaVersion": 1, "relations": [relation]})
        )
        cache = Path(self.temp.name) / "cache"

        def reference_line(dataset="build"):
            data = json.loads((self.output / dataset / "index.json").read_text())
            [[use]] = data["references"].values()
            path = self.output / dataset / data["sources"]["breaks.c"]
            lines = json.loads(gzip.decompress(path.read_bytes()))
            return use["line"], use["text"], lines[use["line"] - 1], len(lines)

        def build_line():
            self.run_build(cache_dir=str(cache), annotations=str(annotations))
            return reference_line()

        expected = (4, "return i->value;", "return i->value;", 5)
        self.assertEqual(build_line(), expected)
        config = {
            "source": str(self.root),
            "output": str(self.output),
            "id": "single",
            "label": "Single",
            "translation_units": ["breaks.c"],
            "reference_globs": ["breaks.c"],
        }
        extract(resolve_config(config))
        self.assertEqual(reference_line("single"), expected)
        [entry] = cache.iterdir()
        saved = json.loads(gzip.decompress(entry.read_bytes()))
        [[use]] = saved["result"]["references"].values()
        use["text"] = "wrong line"
        entry.write_bytes(gzip.compress(json.dumps(saved).encode()))
        self.assertEqual(build_line(), expected)

    def test_unused_headers_use_the_language_of_their_context_command(self):
        # An empty struct takes no storage in C and one byte in C++.
        (self.include / "marker.h").write_text("struct Marker {};\n")
        for name, compiler, source, size in (
            ("++ only in a directory", "/opt/g++-toolchain/bin/cc", "main.c", 0),
            ("C++ suffix", "cc", "main.c++", 1),
        ):
            with self.subTest(name):
                self.commands.clear()
                self.add(source, "int main(void) { return 0; }\n", [compiler])
                self.run_build(header_globs=["include/marker.h"])
                records = self.snapshot()["records"]
                self.assertEqual([r["size"] for r in records], [size])

    def test_overlay_header_without_a_real_file_is_analyzed_but_not_cached(self):
        external = Path(self.temp.name) / "generated.h"
        external.write_text("#define WIDTH long\n")
        overlay = self.build / "overlay.json"
        virtual = {
            "type": "file",
            "name": str(self.include / "virtual.h"),
            "external-contents": str(external),
        }
        overlay.write_text(
            json.dumps({"version": 0, "use-external-names": False, "roots": [virtual]})
        )
        self.commands.clear()
        self.add(
            "main.c",
            '#include "virtual.h"\nstruct Sized { WIDTH value; };\n',
            ["cc", "-I../include", "-ivfsoverlay", str(overlay)],
        )
        cache = Path(self.temp.name) / "cache"
        report = self.run_build(cache_dir=str(cache))
        self.assertEqual(report["status"], "ok")
        self.assertEqual([r["size"] for r in self.snapshot()["records"]], [8])
        self.assertEqual(list(cache.glob("*")), [])

    def test_translation_unit_glob_rejects_a_symlink_out_of_the_source(self):
        external = Path(self.temp.name) / "external.c"
        external.write_text("struct External { int value; };\n")
        (self.root / "linked.c").symlink_to(external)
        with self.assertRaisesRegex(
            ValueError, "Translation unit must be a file inside the source directory"
        ):
            extract(
                resolve_config(
                    {
                        "source": str(self.root),
                        "output": str(self.output),
                        "id": "build",
                        "label": "Build",
                        "translation_unit_globs": ["linked.c"],
                        "references": False,
                    }
                )
            )

    def test_parallel_headers_keep_the_includer_layout_and_serial_results(self):
        (self.include / "a_context.h").write_text(
            '#define EXTRA_WIDE 1\n#include "z_inner.h"\n'
        )
        (self.include / "z_inner.h").write_text(
            "#if EXTRA_WIDE\nstruct Extra { long value; };\n"
            "#else\nstruct Extra { char value; };\n#endif\n"
        )
        self.run_build(header_globs=["include/*.h"])
        serial = self.snapshot()
        self.run_build(header_globs=["include/*.h"], jobs=2)
        parallel = self.snapshot()
        self.assertEqual(parallel["records"], serial["records"])
        self.assertEqual(parallel["references"], serial["references"])
        extra = [r for r in parallel["records"] if r["name"] == "Extra"]
        self.assertEqual(len(extra), 1)
        self.assertEqual(extra[0]["size"], 8)

    def test_cpp_classes_template_instances_bases_and_method_local_types_are_collected(
        self,
    ):
        self.add(
            "model.cpp",
            '#include "model.h"\n'
            "template<class T> struct Box { T *item; };\n"
            "class Base { public: int value; };\n"
            "class Child : public Base { public: Box<Item> payload;\n"
            "int read() { struct MethodLocal { Item *item; }; return payload.item->value; } };\n",
            ["c++", "-std=c++17", "-DWIDE=0", "-I../include"],
        )
        self.run_build()
        data = self.snapshot()
        by_name = {r["name"]: r for r in data["records"]}
        self.assertTrue(
            {"Base", "Child", "Box<T>", "Box<Item>", "MethodLocal"} <= by_name.keys()
        )
        self.assertEqual(by_name["Child"]["kind"], "class")
        fields = by_name["Child"]["fields"]
        self.assertEqual(fields[0]["target"], by_name["Base"]["id"])
        self.assertIsNone(fields[0]["offsetBits"])
        self.assertEqual(fields[1]["target"], by_name["Box<Item>"]["id"])
        self.assertEqual(by_name["Child"]["padding"], [])
        self.assertTrue(
            any(
                ref["function"] == "read"
                for refs in data["references"].values()
                for ref in refs
            )
        )

    def test_anonymous_type_include_paths_do_not_create_layout_variants(self):
        (self.build / "include-link").symlink_to(self.include, target_is_directory=True)
        self.header.write_text("struct Owner { struct { int value; } item; };\n")
        (self.root / "a.c").write_text(
            '#include "model.h"\nint read(struct Owner *o) { return o->item.value; }\n'
        )
        self.commands = [
            {
                "directory": str(directory),
                "file": str(self.root / "a.c"),
                "arguments": [
                    "cc",
                    "-std=c11",
                    "-I" + include,
                    "-c",
                    str(self.root / "a.c"),
                ],
            }
            for directory, include in (
                (self.build, "../include"),
                (self.root, str(self.include)),
                (self.build, "include-link"),
                (
                    self.build,
                    "../" * len(self.build.parts[1:]) + str(self.include).lstrip("/"),
                ),
            )
        ]
        self.database.write_text(json.dumps(self.commands))
        cache = str(self.build / "cache")
        self.run_build(cache_dir=cache)
        first = self.snapshot()
        owners = [r for r in first["records"] if r["name"] == "Owner"]
        self.assertEqual(len(owners), 1)
        self.assertEqual(len(first["records"]), 2)
        field = owners[0]["fields"][0]
        self.assertNotIn("targetVariants", field)
        target = next(r for r in first["records"] if r["id"] == field["target"])
        self.assertEqual(target["fields"][0]["name"], "value")
        self.assertEqual(len(first["references"][field["id"]]), 1)
        self.run_build(cache_dir=cache)
        self.assertEqual(self.snapshot()["records"], first["records"])
        self.assertEqual(self.snapshot()["references"], first["references"])

    def test_c_header_shared_with_cpp_keeps_one_type_and_field_target(self):
        self.header.write_text(
            "#ifndef __cplusplus\ntypedef _Bool bool;\n#endif\n"
            "struct Item { bool ready; struct Item *next; };\n"
            "struct Owner { struct Item *item; };\n"
        )
        self.add(
            "cpp.cpp",
            '#include "model.h"\nbool ready(Owner *o) { return o->item->ready; }\n',
            ["c++", "-std=c++17", "-I../include"],
        )
        for name in ("a", "b"):
            (self.root / f"{name}.c").write_text(
                '#include "model.h"\n'
                f"int read_{name}(struct Owner *o) {{ return o->item->ready; }}\n"
            )
        self.run_build()
        data = self.snapshot()
        self.assertEqual(len(data["records"]), 2)
        item = next(r for r in data["records"] if r["name"] == "Item")
        owner = next(r for r in data["records"] if r["name"] == "Owner")
        self.assertEqual(owner["fields"][0]["target"], item["id"])
        self.assertEqual(item["fields"][1]["target"], item["id"])
        self.assertEqual(
            {r["function"] for r in data["references"][item["fields"][0]["id"]]},
            {"read_a", "read_b", "ready"},
        )

    def test_expression_traversal_keeps_connected_local_types_and_references(self):
        self.header.write_text(
            "struct Item { int value; }; struct Owner { struct Item *item; };\n"
        )
        self.add(
            "expression.c",
            '#include "model.h"\n'
            "int expression(struct Item *p) { return 1 + ({\n"
            "struct StatementLocal { struct Item *item; };\n"
            "struct StatementLocal x = {p}; x.item->value; }); }\n",
            ["cc", "-std=gnu11", "-I../include"],
        )
        self.add(
            "lambda.cpp",
            '#include "model.h"\n'
            "int read_lambda(Item *p) { return 1 + [p] {\n"
            "struct LambdaLocal { Item *item; };\n"
            "LambdaLocal x{p}; return x.item->value; }(); }\n",
            ["c++", "-std=c++17", "-I../include"],
        )
        self.run_build()
        data = self.snapshot()
        records = {r["name"]: r for r in data["records"]}
        for name in ("StatementLocal", "LambdaLocal"):
            field = records[name]["fields"][0]
            self.assertEqual(field["target"], records["Item"]["id"])
            self.assertTrue(data["references"][field["id"]])

    def test_failed_commands_preserve_output_unless_partial_output_is_requested(self):
        self.run_build()
        before = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        self.add("broken.c", '#include "absent.h"\n', ["cc"])
        with self.assertRaises(BuildAnalysisError) as raised:
            self.run_build()
        self.assertEqual(raised.exception.details["analysisCoverage"]["total"], 3)
        self.assertEqual(raised.exception.details["analysisCoverage"]["parsed"], 2)
        self.assertEqual(
            before, {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        )
        result = self.run_build(allow_partial=True, references=False)
        self.assertEqual(result["status"], "partial")
        self.assertFalse(result["analysisCoverage"]["complete"])
        self.assertEqual(self.snapshot()["references"], {})

    def test_changed_include_invalidates_cached_type_layouts(self):
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        self.header.write_text(
            "struct Item { char value; char extra[16]; }; struct Owner { struct Item *item; };\n"
        )
        self.run_build(cache_dir=cache)
        items = [r for r in self.snapshot()["records"] if r["name"] == "Item"]
        self.assertEqual([r["size"] for r in items], [17])

    def test_out_of_tree_generated_types_and_sources_are_included(self):
        external = Path(self.temp.name) / "source-build"
        external.mkdir()
        (external / "generated.h").write_text(
            "typedef struct { long value; } Generated;\n"
        )
        (external / "generated.c").write_text(
            '#include "generated.h"\nlong read_generated(Generated *p) { return p->value; }\n'
        )
        database = external / "compile_commands.json"
        database.write_text(
            json.dumps(
                [
                    {
                        "directory": str(external),
                        "file": "generated.c",
                        "arguments": ["cc", "-c", "generated.c", "-o", "generated.o"],
                    }
                ]
            )
        )
        self.run_build(compilation_database=str(database))
        data = self.snapshot()
        record = next(r for r in data["records"] if r["name"] == "Generated")
        self.assertEqual(record["location"]["file"], "@build/generated.h")
        self.assertEqual(record["size"], 8)
        self.assertIn("@build/generated.c", data["sources"])
        self.assertNotIn(str(self.temp.name), json.dumps(data))
        field = record["fields"][0]
        self.assertEqual(
            data["references"][field["id"]][0]["function"], "read_generated"
        )
        self.assertEqual(
            json.loads(
                gzip.decompress(
                    (
                        self.output / "build" / data["sources"]["@build/generated.h"]
                    ).read_bytes()
                )
            ),
            (external / "generated.h").read_text().splitlines(),
        )

    def test_preprocessing_steps_are_not_mistaken_for_c_translation_units(self):
        self.add("bitfield.c", "block Capability { field cap 4 }\n", ["cc", "-E", "-P"])
        result = self.run_build()
        self.assertTrue(result["analysisCoverage"]["complete"])
        self.assertEqual(result["analysisCoverage"]["total"], 2)
        self.assertEqual(
            result["analysisCoverage"]["excluded"],
            [
                {
                    "file": "bitfield.c",
                    "reason": "preprocessing-only build step",
                }
            ],
        )

    def test_response_file_arguments_preserve_macros_and_quoted_include_paths(self):
        include = self.root / "include space"
        include.mkdir()
        (include / "response.h").write_text("struct Response { int values[COUNT]; };\n")
        (self.build / "flags.rsp").write_text('-I"../include space" -DCOUNT=3')
        self.add("response.c", '#include "response.h"\n', ["cc", "@flags.rsp"])
        self.commands[-1]["command"] = "cc @flags.rsp -c ../response.c -o response.o"
        del self.commands[-1]["arguments"]
        self.database.write_text(json.dumps(self.commands))
        self.run_build()
        response = next(
            r for r in self.snapshot()["records"] if r["name"] == "Response"
        )
        self.assertEqual(response["size"], 12)

    def test_cached_vfs_overlay_uses_updated_external_contents(self):
        header = self.root / "overlay.h"
        header.write_text("struct Overlay { char bytes[4]; };\n")
        external = Path(self.temp.name) / "overlay-content.h"
        external.write_text(header.read_text())
        overlay = self.root / "overlay.json"
        overlay.write_text(
            json.dumps(
                {
                    "version": 0,
                    "use-external-names": False,
                    "roots": [
                        {
                            "type": "file",
                            "name": str(header),
                            "external-contents": str(external),
                        }
                    ],
                }
            )
        )
        self.add(
            "overlay.c", '#include "overlay.h"\n', ["cc", "-ivfsoverlay", str(overlay)]
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        self.assertEqual(
            next(r for r in self.snapshot()["records"] if r["name"] == "Overlay")[
                "size"
            ],
            4,
        )
        external.write_text("struct Overlay { char bytes[9]; };\n")
        self.run_build(cache_dir=cache)
        self.assertEqual(
            next(r for r in self.snapshot()["records"] if r["name"] == "Overlay")[
                "size"
            ],
            9,
        )

    def test_member_pointer_template_arguments_keep_distinct_records_and_cached_links(
        self,
    ):
        prefix = (
            "struct Left { int value; }; struct Right { int value; };\n"
            "template<class Member> struct Slot { Member member; };\n"
        )
        body = "struct Slots { Slot<int Left::*> left; };\n"
        usage = "int read(Slots *s, Left *a) { return a->*(s->left.member); }\n"
        self.add("members.cpp", prefix + body + usage, ["c++", "-std=c++17"])
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        body = "struct Slots { Slot<int Left::*> left; Slot<int Right::*> right; };\n"
        (self.root / "members.cpp").write_text(prefix + body + usage)
        self.run_build(cache_dir=cache)
        data = self.snapshot()
        records = {r["id"]: r for r in data["records"]}
        slots = next(r for r in records.values() if r["name"] == "Slots")
        targets = [f["target"] for f in slots["fields"]]
        self.assertEqual(len(set(targets)), 2)
        self.assertIn("Left::*", records[targets[0]]["fields"][0]["type"])
        self.assertIn("Right::*", records[targets[1]]["fields"][0]["type"])
        self.assertIn(records[targets[0]]["fields"][0]["id"], data["references"])

    def test_function_template_arguments_keep_exception_specifications(self):
        self.add(
            "opaque-function.cpp",
            "template<class F> struct Box { char bytes[7]; };\n"
            "using Alias = Box<void() noexcept>; Alias value;\n",
            ["c++", "-std=c++17"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        alias = next(r for r in self.snapshot()["records"] if r["name"] == "Alias")
        self.assertEqual(alias["size"], 7)

        self.add(
            "function-types.cpp",
            "template<class> struct Impl;\n"
            "#define DECL(N) template<class R, class... A> "
            "struct Impl<R(A...) noexcept(N)> { char data[N ? 7 : 3]; };\n"
            "DECL(false) DECL(true)\n"
            "struct Pair { Impl<void()> a; Impl<void() noexcept> b; };\n",
            ["c++", "-std=c++17"],
        )
        self.run_build()
        records = {r["id"]: r for r in self.snapshot()["records"]}
        pair = next(r for r in records.values() if r["name"] == "Pair")
        targets = [f["target"] for f in pair["fields"]]
        self.assertEqual(len(set(targets)), 2)
        self.assertEqual([records[t]["size"] for t in targets], [3, 7])

    def test_lambda_template_arguments_keep_their_capture_layouts(self):
        self.add(
            "lambda-types.cpp",
            "struct Payload { int value; };\n"
            "template<class F> struct Guard { F fn; bool engaged; };\n"
            "template<class F> Guard<F> guard(F f) { return {f,true}; }\n"
            "void use(Payload *p) { auto a=guard([p]{++p->value;}); "
            "auto b=guard([p,q=p]{p->value+=q->value;}); }\n",
            ["c++", "-std=c++17"],
        )
        self.run_build()
        records = {r["id"]: r for r in self.snapshot()["records"]}
        guards = [
            r
            for r in records.values()
            if r.get("tag") == "Guard" and r["size"] is not None
        ]
        self.assertEqual(sorted(r["size"] for r in guards), [16, 24])
        captures = [records[r["fields"][0]["target"]] for r in guards]
        self.assertEqual(sorted(len(r["fields"]) for r in captures), [1, 2])
        self.assertEqual(len({r["id"] for r in captures}), 2)

    def test_class_value_template_arguments_keep_targets_and_cached_references(self):
        prefix = (
            "struct Tag { int value; }; struct Left { int value; }; "
            "struct Right { double value; };\n"
            "template<class T, Tag Name> struct Slot { T *ptr; };\n"
        )
        body = "struct Root { Slot<Left, Tag{1}> first; };\n"
        usage = "int read(Root *r) { return r->first.ptr->value; }\n"
        self.add("class-values.cpp", prefix + body + usage, ["c++", "-std=c++20"])
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        body = (
            "struct Root { Slot<Left, Tag{1}> first; Slot<Right, Tag{1}> second; "
            "Slot<Left, Tag{2}> third; };\n"
        )
        (self.root / "class-values.cpp").write_text(prefix + body + usage)
        self.run_build(cache_dir=cache)
        data = self.snapshot()
        records = {r["id"]: r for r in data["records"]}
        root = next(r for r in records.values() if r["name"] == "Root")
        targets = [f["target"] for f in root["fields"]]
        self.assertEqual(len(set(targets)), 3)
        self.assertTrue(all(records[t]["name"].startswith("Slot<") for t in targets))
        self.assertEqual(
            [records[records[t]["fields"][0]["target"]]["name"] for t in targets],
            ["Left", "Right", "Left"],
        )
        self.assertIn(records[targets[0]]["fields"][0]["id"], data["references"])

    def test_template_anonymous_members_keep_cached_fields_and_references(
        self,
    ):
        self.add(
            "this-fields.cpp",
            "struct Payload { int value; };\n"
            "template<class T> struct Box { int count; union { "
            "struct { T *ptr; int tag; }; T *other; }; T *get() {return ptr;} };\n"
            "template<class T> struct Bare { union { T *ptr; int value; }; };\n"
            "Box<Payload> instance; int read() {return instance.get()->value;}\n",
            ["c++", "-std=c++17"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache, reference_globs=["no-references.cpp"])
        primary = next(
            r
            for r in self.snapshot()["records"]
            if r["tag"] == "Box" and r["size"] is None
        )
        self.assertEqual(len(primary["fields"]), 2)
        self.assertTrue(primary["fields"][1]["anonymous"])
        self.assertIsNotNone(primary["fields"][1]["target"])
        bare = next(r for r in self.snapshot()["records"] if r["tag"] == "Bare")
        self.assertEqual(len(bare["fields"]), 1)
        self.assertTrue(bare["fields"][0]["anonymous"])
        self.assertIsNotNone(bare["fields"][0]["target"])
        self.run_build(cache_dir=cache)
        self.assertIn(primary["fields"][1]["id"], self.snapshot()["references"])

    def test_codegen_flags_do_not_hide_forwarded_preprocessor_definitions(self):
        self.add(
            "options.c",
            "struct Options { char bytes[COUNT]; int value; };\n",
            [
                "cc",
                "-Wp,-DCOUNT=7",
                "-fno-link-libatomic",
                "-fpch-deps",
                "-fmodule-local-hints",
                "-fno-module-local-hints",
                "-o",
                "@OUTPUT@",
                "-MF",
                "@DEPFILE@",
                "-fzero-init-padding-bits=all",
                "-fvect-cost-model=very-cheap",
                "-mpreferred-stack-boundary=3",
                "-mindirect-branch=thunk-extern",
                "-mindirect-branch-register",
                "-maccumulate-outgoing-args",
                "-fno-allow-store-data-races",
                "-fmin-function-alignment=16",
                "-finline-stringops=memset",
                "-fconserve-stack",
                "-fno-tree-sra",
                "-fno-tree-ch",
                "-mrecord-mcount",
                "-fno-tree-switch-conversion",
                "-fira-hoist-pressure",
                "-fno-guess-branch-probability",
                "-fno-fp-int-builtin-inexact",
                "-fira-region=one",
                "-freorder-blocks-algorithm=simple",
                "-fstack-check=no",
                "-flifetime-dse=1",
                "--param",
                "large-stack-frame=4",
                "-mllvm",
                "-instcombine-lower-dbg-declare=0",
                "-Xclang",
                "-fuse-ctor-homing",
                "-fno-tree-loop-distribute-patterns",
                "-fno-toplevel-reorder",
                "-malign-data=abi",
                "-mno-direct-extern-access",
                "-mmanual-endbr",
                "-mmemcpy-strategy=unrolled_loop:16:noalign,libcall:-1:noalign",
                "-mmemset-strategy=unrolled_loop:16:noalign,libcall:-1:noalign",
                "-mabi=ms",
            ],
        )
        self.run_build()
        record = next(r for r in self.snapshot()["records"] if r["name"] == "Options")
        self.assertEqual(record["size"], 12)
        self.assertEqual(record["fields"][0]["size"], 7)
        self.assertEqual(record["fields"][1]["offsetBits"], 64)

    def test_reference_scope_and_cached_reference_data_do_not_limit_type_collection(
        self,
    ):
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        original = self.snapshot()["records"]
        report = self.run_build(cache_dir=cache, reference_globs=["a.c"])
        data = self.snapshot()
        self.assertEqual(data["records"], original)
        self.assertEqual(report["referenceCoverage"]["parsed"], 1)
        self.assertEqual(
            {ref["function"] for refs in data["references"].values() for ref in refs},
            {"read_a"},
        )
        self.run_build(cache_dir=cache, references=False)
        self.assertEqual(self.snapshot()["records"], original)
        self.assertEqual(self.snapshot()["references"], {})

    def test_typedefs_keep_field_spelling_and_links_without_extra_cards(self):
        self.add(
            "aliases.c",
            "typedef unsigned long counter_t;\n"
            "typedef int (*callback_t)(int);\n"
            "struct Object { int value; };\n"
            "typedef struct Object ObjectAlias;\n"
            "typedef struct Object *object_ptr;\n"
            "struct UsesAliases { counter_t count; callback_t callback; object_ptr object; };\n",
            ["cc"],
        )
        self.run_build()
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertFalse(any(r["kind"] == "typedef" for r in records.values()))
        obj = next(r for r in records.values() if r["tag"] == "Object")
        self.assertIn("ObjectAlias", obj["aliases"])
        fields = records["UsesAliases"]["fields"]
        self.assertEqual(
            [f["type"] for f in fields], ["counter_t", "callback_t", "object_ptr"]
        )
        self.assertEqual(fields[2]["target"], obj["id"])

    def test_compiler_injected_types_do_not_create_records_without_source(self):
        self.add(
            "builtin.c",
            "typedef __builtin_va_list local_args;\n"
            "void take(int n, ...) { __builtin_va_list ap; __builtin_va_start(ap,n); __builtin_va_end(ap); }\n",
            ["cc"],
        )
        self.run_build()
        data = self.snapshot()
        self.assertNotIn("local_args", {r["name"] for r in data["records"]})
        for record in data["records"]:
            self.assertIn(record["location"]["file"], data["sources"])
            for field in record["fields"]:
                self.assertIn(field["location"]["file"], data["sources"])

    def test_reference_members_use_pointer_storage_and_nonobject_aliases_have_no_layout(
        self,
    ):
        self.add(
            "reference.cpp",
            "struct Large { long values[4]; };\n"
            "struct Reference { Large &value; };\n"
            "using reference_t = Large&;\n"
            "typedef int function_t(int);\n",
            ["c++", "-std=c++17"],
        )
        self.run_build()
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertEqual(records["Large"]["size"], 32)
        self.assertEqual(records["Reference"]["size"], 8)
        self.assertEqual(records["Reference"]["fields"][0]["size"], 8)
        self.assertNotIn("reference_t", records)
        self.assertNotIn("function_t", records)

    def test_scope_reads_dependency_layouts_but_excludes_tests_and_dependency_cards(
        self,
    ):
        (self.root / "vendor").mkdir()
        (self.root / "vendor/dependency.h").write_text(
            "struct External { long value; };\n"
        )
        self.add(
            "product.c",
            '#include "vendor/dependency.h"\nstruct Product { struct External data; int value; };\n',
            ["cc"],
        )
        self.add("test-broken.c", "#error tests are outside this dataset\n", ["cc"])
        result = self.run_build(exclude_globs=["vendor/**", "test-*.c"])
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertNotIn("External", records)
        product = records["Product"]
        self.assertEqual(product["size"], 16)
        self.assertEqual(product["fields"][1]["offsetBits"], 64)
        self.assertIsNone(product["fields"][0]["target"])
        self.assertTrue(result["analysisCoverage"]["complete"])
        self.assertEqual(result["analysisCoverage"]["total"], 3)

    def test_function_local_types_are_kept_only_when_members_connect_to_project_types(
        self,
    ):
        self.add(
            "locals.c",
            '#include "model.h"\nvoid work(void) {\n'
            "struct Detached { int value; };\n"
            "struct Nested { struct Item *item; };\n"
            "struct Connected { struct Nested nested; };\n"
            "struct Detached d; struct Connected c; d.value = 1; c.nested.item = 0;\n}\n",
            ["cc", "-I../include"],
        )
        self.run_build()
        data = self.snapshot()
        names = {r["name"] for r in data["records"]}
        self.assertTrue({"Nested", "Connected"} <= names)
        self.assertFalse({"Detached", "Local"} & names)
        fields = {f["id"] for r in data["records"] for f in r["fields"]}
        self.assertLessEqual(data["references"].keys(), fields)

    def test_macro_records_in_function_statements_keep_distinct_member_links(self):
        self.add(
            "macro.c",
            '#include "model.h"\n'
            "#define PAIRS() union { struct Item *item; long raw; } first; union { struct Owner *owner; int raw; } second\n"
            "void run(void) { PAIRS(); first.item = 0; second.owner = 0; }\n",
            ["cc", "-I../include"],
        )
        self.run_build()
        data = self.snapshot()
        unions = [r for r in data["records"] if r["kind"] == "union"]
        self.assertEqual(len(unions), 2)
        self.assertNotEqual(unions[0]["id"], unions[1]["id"])
        names = {r["id"]: r["name"] for r in data["records"]}
        self.assertEqual(
            {names[r["fields"][0]["target"]] for r in unions}, {"Item", "Owner"}
        )

    def test_deep_expressions_do_not_limit_types_or_member_references(self):
        self.commands.clear()
        self.add(
            "deep.c",
            "struct Deep { int value; };\n"
            "int deep(struct Deep *p) { struct Local { struct Deep *item; }; return "
            + "p->value"
            + "+0" * 1500
            + "; }\n",
            ["cc"],
        )
        self.run_build()
        data = self.snapshot()
        records = {r["name"]: r for r in data["records"]}
        self.assertEqual(records["Local"]["fields"][0]["target"], records["Deep"]["id"])
        self.assertEqual(
            [
                r["function"]
                for r in data["references"][records["Deep"]["fields"][0]["id"]]
            ],
            ["deep"],
        )

    def test_local_macro_typedefs_do_not_rename_global_types_or_conflict(self):
        self.add(
            "aliases-local.c",
            '#include "model.h"\n'
            "#define ALIASES() do { typedef struct Item _temporary; _temporary *p = 0; } while(0); do { typedef struct Owner _temporary; _temporary *p = 0; } while(0)\n"
            "void use(void) { ALIASES(); }\n",
            ["cc", "-I../include"],
        )
        self.run_build()
        records = self.snapshot()["records"]
        self.assertTrue({"Item", "Owner"} <= {r["name"] for r in records})
        self.assertFalse(any("_temporary" in r["aliases"] for r in records))

    def test_unused_headers_are_collected_with_the_existing_profile_flags(self):
        (self.include / "unused.h").write_text(
            "#pragma once\nstruct Unused { struct Item *item; };\n"
            "#if OPTIONAL\nstruct Disabled { long value; };\n#endif\n"
        )
        (self.include / "excluded.h").write_text("#error not part of this product\n")
        config = resolve_config(
            {
                "source": str(self.root),
                "output": str(self.output),
                "id": "build",
                "label": "Build",
                "headers": ["include/model.h"],
                "include_dirs": ["include"],
                "defines": ["WIDE=1"],
                "translation_unit_globs": ["owner.c", "frag.c"],
                "header_globs": ["include/*.h"],
                "exclude_globs": ["include/excluded.h"],
                "jobs": 1,
            }
        )
        result = extract(config)
        data = self.snapshot()
        records = {r["name"]: r for r in data["records"]}
        self.assertEqual(records["Item"]["size"], 8)
        self.assertEqual(
            records["Unused"]["fields"][0]["target"], records["Item"]["id"]
        )
        self.assertNotIn("Disabled", records)
        self.assertTrue(result["analysisCoverage"]["complete"])
        self.assertEqual(
            result["analysisCoverage"]["headers"], {"total": 2, "supplemental": 1}
        )

    def test_unused_headers_inherit_a_cpp_compilation_context(self):
        self.commands.clear()
        self.add(
            "main.cpp", "struct Main { int v; };\n", ["c++", "-std=c++17", "-DACTIVE=1"]
        )
        (self.root / "unused.hpp").write_text(
            "#if ACTIVE\nnamespace ns { class Unused { public: int v; }; }\n#endif\n"
        )
        self.run_build(header_globs=["*.hpp"])
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertEqual(records["Unused"]["kind"], "class")

    def test_unused_headers_choose_contexts_from_unified_sources_and_matching_names(
        self,
    ):
        self.commands.clear()
        for directory in ("engine/a", "engine/b", "build/unified"):
            (self.root / directory).mkdir(parents=True)
        (self.root / "engine/a/unused.cpp").write_text(
            "struct First { char data[WIDTH]; };\n"
        )
        (self.root / "engine/b/implementation.cpp").write_text(
            "struct Second { char data[WIDTH]; };\n"
        )
        self.add(
            "build/unified/a.cpp",
            '#include "../../engine/a/unused.cpp"\n',
            ["c++", "-std=c++17", "-DWIDTH=13"],
        )
        self.add(
            "build/unified/b.cpp",
            '#include "../../engine/b/implementation.cpp"\n',
            ["c++", "-std=c++17", "-DWIDTH=7"],
        )
        (self.root / "engine/b/private.h").write_text(
            "struct Private { char data[WIDTH]; };\n"
        )
        (self.root / "engine/b/unused.h").write_text(
            "struct Unused { char data[WIDTH]; };\n"
        )
        self.run_build(header_globs=["engine/b/*.h"])
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertEqual(records["Private"]["size"], 7)
        self.assertEqual(records["Unused"]["size"], 13)

    def test_build_headers_can_supply_prerequisites_for_unused_internal_headers(self):
        (self.include / "prerequisite.h").write_text(
            "#pragma once\ntypedef struct { int value; } Prerequisite;\n"
        )
        (self.include / "unused.h").write_text(
            "struct Additional { Prerequisite data; };\n"
        )
        self.run_build(
            headers=["include/prerequisite.h"], header_globs=["include/unused.h"]
        )
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertEqual(
            records["Additional"]["fields"][0]["target"], records["Prerequisite"]["id"]
        )

    def test_standalone_header_is_not_rejected_for_an_unrelated_implementation_signature(
        self,
    ):
        self.commands.clear()
        self.add("entry.c", "static int helper(int value) { return value; }\n", ["cc"])
        (self.root / "unused.h").write_text(
            "long helper(long value);\nstruct Additional { long value; };\n"
        )
        self.run_build(header_globs=["unused.h"])
        records = self.snapshot()["records"]
        self.assertEqual([(r["name"], r["size"]) for r in records], [("Additional", 8)])
        before = (self.output / "build/index.json").read_bytes()
        (self.root / "unused.h").write_text(
            "struct Broken { nonexistent_type value; };\n"
        )
        with self.assertRaises(BuildAnalysisError):
            self.run_build(header_globs=["unused.h"])
        self.assertEqual((self.output / "build/index.json").read_bytes(), before)

    def test_forward_record_typedefs_merge_into_their_definition(self):
        self.header.write_text(
            "#pragma once\ntypedef struct Hidden Hidden;\nstruct Owner { Hidden *item; };\n"
        )
        (self.root / "a.c").write_text(
            '#include "model.h"\nHidden *pass(Hidden *h) { return h; }\n'
        )
        (self.root / "b.c").write_text(
            '#include "model.h"\nstruct Hidden { long value; };\n'
        )
        self.run_build()
        records = self.snapshot()["records"]
        hidden = [r for r in records if r["name"] == "Hidden"]
        self.assertEqual(len(hidden), 1)
        self.assertEqual(hidden[0]["kind"], "struct")
        owner = next(r for r in records if r["name"] == "Owner")
        self.assertEqual(owner["fields"][0]["target"], hidden[0]["id"])

    def test_opaque_declarations_remain_visible_when_the_build_has_no_definition(self):
        self.add(
            "opaque.c", "struct Opaque;\nstruct Handle { struct Opaque *p; };\n", ["cc"]
        )
        self.run_build()
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertTrue(records["Opaque"]["incomplete"])
        self.assertIsNone(records["Opaque"]["size"])
        self.assertEqual(
            records["Handle"]["fields"][0]["target"], records["Opaque"]["id"]
        )

    def test_project_forward_declarations_do_not_import_external_members_without_sources(
        self,
    ):
        external = Path(self.temp.name) / "external.h"
        external.write_text("struct Foreign { int member; };\n")
        self.add(
            "external.c",
            f'struct Foreign;\n#include "{external}"\nstruct ForeignHolder {{ struct Foreign *p; }};\n',
            ["cc"],
        )
        self.run_build()
        data = self.snapshot()
        foreign = next(r for r in data["records"] if r["name"] == "Foreign")
        self.assertTrue(foreign["incomplete"])
        self.assertEqual(foreign["fields"], [])
        self.assertEqual(foreign["padding"], [])
        owner = next(r for r in data["records"] if r["name"] == "ForeignHolder")
        self.assertEqual(owner["fields"][0]["target"], foreign["id"])

    def test_cpp_driver_controls_language_for_c_suffix_and_virtual_storage_is_not_padding(
        self,
    ):
        self.add(
            "cpp.c",
            "#ifdef __cplusplus\nclass Virtual { public: virtual void run(); int value; };\n#endif\n",
            ["g++"],
        )
        self.run_build()
        record = next(r for r in self.snapshot()["records"] if r["name"] == "Virtual")
        self.assertEqual(record["kind"], "class")
        self.assertEqual(record["fields"][0]["offsetBits"], 64)
        self.assertEqual(record["padding"], [])

    def test_template_self_references_do_not_duplicate_the_injected_class_name(self):
        self.add(
            "self.cpp",
            '#include "model.h"\n'
            "template<class T> class Holder { public: T value; Holder()=default; Holder(const Holder&)=delete; };\n"
            "Holder<Item> holder;\n",
            ["c++", "-std=c++17", "-I../include"],
        )
        self.run_build()
        records = {r["name"]: r for r in self.snapshot()["records"]}
        self.assertIn("Holder<T>", records)
        self.assertEqual(records["Holder<Item>"]["size"], 4)
        item = next(
            r
            for r in self.snapshot()["records"]
            if r["name"] == "Item" and r["size"] == 4
        )
        self.assertEqual(records["Holder<Item>"]["fields"][0]["target"], item["id"])

    def test_noexcept_in_an_identifier_does_not_split_an_injected_template(self):
        self.add(
            "guard.cpp",
            "template<class T> struct guard_noexceptions { bool done; "
            "guard_noexceptions(guard_noexceptions&& other): done(other.done) {} };\n"
            "using Guard = guard_noexceptions<int>; struct GuardOwner { Guard g; };\n"
            "bool read(const Guard& g) { return g.done; }\n",
            ["c++", "-std=c++17"],
        )
        cache = str(Path(self.temp.name) / "cache")
        self.run_build(cache_dir=cache)
        records = self.snapshot()["records"]
        guards = [r for r in records if r["tag"] == "guard_noexceptions"]
        self.assertEqual(len(guards), 2)
        self.assertTrue(all("@exception-spec:" not in r["id"] for r in guards))
        concrete = next(r for r in guards if r["size"] is not None)
        owner = next(r for r in records if r["name"] == "GuardOwner")
        self.assertEqual(owner["fields"][0]["target"], concrete["id"])
        references = self.snapshot()["references"][concrete["fields"][0]["id"]]
        self.assertTrue(any(r["function"] == "read" for r in references))

    def test_template_self_reference_keeps_implicit_anonymous_union_fields(self):
        self.add(
            "union.cpp",
            '#include "model.h"\n'
            "template<class T> struct Choice { bool has; union { T value; long error; }; "
            "Choice(const Choice&) = delete; };\n"
            "struct Result { Choice<Item> choice; };\n",
            ["c++", "-std=c++17", "-I../include"],
        )
        self.run_build()
        records = {r["id"]: r for r in self.snapshot()["records"]}
        for name in ("Choice<T>", "Choice<Item>"):
            record = next(r for r in records.values() if r["name"] == name)
            self.assertEqual(len(record["fields"]), 2)
            union = records[record["fields"][1]["target"]]
            self.assertEqual([f["name"] for f in union["fields"]], ["value", "error"])
        concrete = next(r for r in records.values() if r["name"] == "Choice<Item>")
        self.assertEqual(concrete["size"], 16)
        self.assertEqual(concrete["fields"][1]["offsetBits"], 64)

    def test_union_template_self_reference_keeps_anonymous_tag_fields(self):
        self.add(
            "tagged.cpp",
            "template<class T> union Choice { struct { int tag; }; "
            "struct Leaf { int tag; T value; } leaf; Choice *next; };\n"
            "struct Root { Choice<int> choice; };\n",
            ["c++", "-std=c++17"],
        )
        self.run_build()
        records = {r["id"]: r for r in self.snapshot()["records"]}
        for name in ("Choice<T>", "Choice<int>"):
            record = next(r for r in records.values() if r["name"] == name)
            self.assertEqual(len(record["fields"]), 3)
            tag = records[record["fields"][0]["target"]]
            self.assertEqual([f["name"] for f in tag["fields"]], ["tag"])
        concrete = next(r for r in records.values() if r["name"] == "Choice<int>")
        self.assertEqual(concrete["kind"], "union")
        self.assertTrue(all(f["offsetBits"] == 0 for f in concrete["fields"]))

    def test_lambda_array_parameters_decay_without_changing_real_array_captures(self):
        (self.include / "captured.h").write_text("struct Node { int value; };\n")
        for file, declaration, setup, capture, size, storage in (
            ("parameter.cpp", "Node *nodes[4], int count", "", "nodes,count", 16, 8),
            ("implicit.cpp", "Node *nodes[4], int count", "", "=", 16, 8),
            (
                "local.cpp",
                "Node *node, int count",
                "Node *nodes[4] = {node};",
                "nodes,count",
                40,
                32,
            ),
            (
                "reference.cpp",
                "Node *(&nodes)[4], int count",
                "",
                "nodes,count",
                40,
                32,
            ),
        ):
            self.add(
                file,
                '#include "captured.h"\n'
                f"int capture({declaration}) {{ {setup} auto fn = [{capture}] {{ "
                "return nodes[0]->value + count; }; return fn(); }\n",
                ["c++", "-std=c++17", "--target=x86_64-pc-linux-gnu", "-I../include"],
            )
            self.run_build()
            closure = next(
                r
                for r in self.snapshot()["records"]
                if r["anonymous"]
                and r["kind"] == "class"
                and r["location"]["file"] == file
            )
            self.assertEqual(closure["size"], size)
            self.assertEqual(closure["fields"][0]["size"], storage)
            self.assertEqual(closure["fields"][1]["offsetBits"], storage * 8)
