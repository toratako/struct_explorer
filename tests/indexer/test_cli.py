"""Exercise the public CLI with JSON, stdin and an unrelated C project."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[2]
CLI = ROOT / "tools/indexer/cli.py"


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "source with spaces"
        for directory in ("api", "settings", "lib"):
            (self.source / directory).mkdir(parents=True)
        (self.source / "api/model.h").write_text(
            '#include "build.h"\n'
            "typedef struct Node { int values[COUNT]; struct Node *next; } Node;\n"
        )
        (self.source / "api/other.h").write_text(
            "typedef union { int a; char b; } Other;\n"
        )
        (self.source / "settings/build.h").write_text(
            "#ifndef COUNT\n#define COUNT 2\n#endif\n"
        )
        (self.source / "lib/use.c").write_text(
            '#include "model.h"\nint read_node(Node *n) { return n->values[0]; }\n'
        )
        (self.source / "COPYING").write_text("Example license ✓\n")
        self.config = {
            "source": self.source.name,
            "output": "result",
            "id": "example",
            "label": "Example",
            "headers": ["api/model.h"],
            "include_dirs": ["api", "settings"],
            "reference_globs": ["lib/*.c"],
            "license": "COPYING",
        }
        self.path = self.base / "project.json"
        self.path.write_text(json.dumps(self.config))

    def cli(self, *args, stdin=None, cwd=None, no_site=False):
        return subprocess.run(
            [sys.executable, *(["-S"] if no_site else []), str(CLI), *args],
            cwd=cwd or self.base,
            input=stdin,
            text=True,
            capture_output=True,
        )

    def result(self, process, output="result"):
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(process.stderr, "")
        result = json.loads(process.stdout)
        data = json.loads((self.base / output / "example/index.json").read_text())
        return result, data

    def test_arguments_file_and_stdin_generate_equivalent_snapshots(self):
        args = self.cli(
            str(self.source),
            "--output",
            "args",
            "--id",
            "example",
            "--label",
            "Example",
            "--header",
            "api/model.h",
            "-I",
            "api",
            "-I",
            "settings",
            "--reference-glob",
            "lib/*.c",
            "--license",
            "COPYING",
            "--json",
        )
        first, arguments = self.result(args, "args")
        _, from_file = self.result(
            self.cli("--config", str(self.path), "--json", cwd=ROOT)
        )
        _, stdin = self.result(
            self.cli(
                "--config",
                "-",
                "--output",
                "stdin",
                "--json",
                stdin=json.dumps(self.config),
            ),
            "stdin",
        )
        self.assertEqual(arguments, from_file)
        self.assertEqual(arguments, stdin)
        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["types"], 1)
        self.assertEqual(first["references"], 1)
        self.assertEqual(
            first["referenceCoverage"], {"parsed": 1, "total": 1, "skipped": []}
        )
        self.assertEqual(arguments["meta"]["headers"], ["api/model.h"])
        self.assertTrue(arguments["meta"]["target"])
        record = arguments["records"][0]
        self.assertEqual(record["name"], "Node")
        self.assertEqual(record["fields"][0]["size"], 8)
        self.assertEqual(record["fields"][1]["target"], record["id"])
        self.assertNotIn(str(self.source), json.dumps(arguments))
        self.assertEqual(
            (self.base / "args/example/LICENSE.txt").read_text(), "Example license ✓\n"
        )

    def test_translation_unit_cli_extracts_private_types_without_headers_or_references(
        self,
    ):
        (self.source / "lib/private.c").write_text(
            "struct Private { long state; };\n"
            "long state(struct Private *p) { return p->state; }\n"
        )
        (self.source / "lib/another.c").write_text("struct Another { int count; };\n")
        self.config["headers"] = []
        self.path.write_text(json.dumps(self.config))
        result, data = self.result(
            self.cli(
                "--config",
                str(self.path),
                "--translation-unit",
                "lib/private.c",
                "--translation-unit",
                "lib/another.c",
                "--no-references",
                "--json",
            )
        )
        self.assertEqual({r["name"] for r in data["records"]}, {"Private", "Another"})
        self.assertEqual(
            data["meta"]["translationUnits"], ["lib/private.c", "lib/another.c"]
        )
        self.assertEqual(data["references"], {})
        self.assertEqual(
            result["referenceCoverage"], {"parsed": 0, "total": 0, "skipped": []}
        )

    def test_profile_recipe_recreates_build_inputs_and_preserves_output_on_failure(
        self,
    ):
        (self.base / "build-settings.h").write_text("#define COUNT 7\n")
        script = (
            "import json,sys; from pathlib import Path; p=Path(sys.argv[1]); "
            "(p/'generated.c').write_text('#include \"config.h\"\\nstruct Generated { int values[COUNT]; };\\n'); "
            "(p/'compile_commands.json').write_text(json.dumps(["
            "{'directory':str(p),'file':'generated.c','arguments':['cc','-c','generated.c']}]))"
        )
        self.config = {
            "source": self.source.name,
            "output": "result",
            "id": "example",
            "label": "Example",
            "compilation_database": "build/compile_commands.json",
            "jobs": 2,
            "build": {
                "directory": "build",
                "commands": [{"argv": [sys.executable, "-c", script, "{build}"]}],
                "inputs": {"config.h": "build-settings.h"},
                "configuration_files": ["config.h"],
            },
        }
        self.path.write_text(json.dumps(self.config))
        build = self.base / "separate build"
        result, data = self.result(
            self.cli(
                "--config",
                str(self.path),
                "--prepare",
                "--build-dir",
                str(build),
                "--json",
            )
        )
        self.assertTrue(result["analysisCoverage"]["complete"])
        self.assertEqual(data["records"][0]["size"], 28)
        recorded = json.loads(
            (self.base / "result/example/compilation.json").read_text()
        )
        self.assertEqual(recorded["build"]["inputs"]["config.h"], "#define COUNT 7\n")
        self.assertEqual(
            recorded["build"]["configuration"]["config.h"], "#define COUNT 7\n"
        )
        before = {
            p: p.read_bytes() for p in (self.base / "result").rglob("*") if p.is_file()
        }
        self.config["build"]["commands"] = [
            {"argv": [sys.executable, "-c", "raise SystemExit(7)"]}
        ]
        self.path.write_text(json.dumps(self.config))
        failed = self.cli(
            "--config", str(self.path), "--prepare", "--build-dir", str(build), "--json"
        )
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(failed.stdout, "")
        self.assertIn(
            "Build step 1 failed", json.loads(failed.stderr)["error"]["message"]
        )
        self.assertEqual(
            before,
            {
                p: p.read_bytes()
                for p in (self.base / "result").rglob("*")
                if p.is_file()
            },
        )

    def test_prepare_creates_include_directory_before_analysis(self):
        (self.source / "api/model.h").write_text(
            '#include "build.h"\nstruct Generated { char values[COUNT]; };\n'
        )
        self.config.update(
            include_dirs=["build/generated"],
            references=False,
            build={
                "directory": "build",
                "commands": [
                    {
                        "argv": [
                            sys.executable,
                            "-c",
                            "from pathlib import Path; p=Path('generated'); "
                            "p.mkdir(exist_ok=True); "
                            "(p/'build.h').write_text('#define COUNT 7\\n')",
                        ]
                    }
                ],
            },
        )
        self.path.write_text(json.dumps(self.config))
        _, data = self.result(
            self.cli(
                "--config",
                str(self.path),
                "--prepare",
                "--build-dir",
                str(self.base / "separate build"),
                "--json",
            )
        )
        self.assertEqual(data["records"][0]["size"], 7)
        before = (self.base / "result/example/index.json").read_bytes()
        self.config["include_dirs"] = ["build/missing"]
        self.path.write_text(json.dumps(self.config))
        failed = self.cli("--config", str(self.path), "--prepare", "--json")
        self.assertEqual(failed.returncode, 1)
        self.assertIn("Include directory does not exist", failed.stderr)
        self.assertEqual((self.base / "result/example/index.json").read_bytes(), before)

    def test_prepare_generates_entry_header_and_rejects_missing_output(self):
        self.config.update(
            headers=["generated.h"],
            references=False,
            build={
                "directory": "build",
                "commands": [
                    {
                        "argv": [
                            sys.executable,
                            "-c",
                            "from pathlib import Path; import sys; "
                            "Path(sys.argv[1]).write_text('struct Generated { char data[9]; };\\n')",
                            "{source}/generated.h",
                        ]
                    }
                ],
            },
        )
        self.path.write_text(json.dumps(self.config))
        _, data = self.result(
            self.cli("--config", str(self.path), "--prepare", "--json")
        )
        self.assertEqual(data["records"][0]["size"], 9)
        before = (self.base / "result/example/index.json").read_bytes()
        self.config["headers"] = ["build/missing.h"]
        self.path.write_text(json.dumps(self.config))
        failed = self.cli("--config", str(self.path), "--prepare", "--json")
        self.assertEqual(failed.returncode, 1)
        self.assertIn("Analysis input does not exist", failed.stderr)
        self.assertEqual((self.base / "result/example/index.json").read_bytes(), before)

    def test_cli_replaces_json_lists_and_scalar_values(self):
        self.config.update(
            defines=["COUNT=6", "CONFIG_ONLY=1"],
            target="x86_64-pc-linux-gnu",
            references=False,
        )
        self.path.write_text(json.dumps(self.config))
        _, data = self.result(
            self.cli(
                "--config",
                str(self.path),
                "--json",
                "-D",
                "COUNT=3",
                "--target",
                "i386-pc-linux-gnu",
                "--std",
                "c11",
                "--references",
            )
        )
        self.assertEqual(data["records"][0]["fields"][0]["size"], 12)
        self.assertEqual(data["records"][0]["fields"][1]["size"], 4)
        self.assertEqual(data["meta"]["target"], "i386-pc-linux-gnu")
        self.assertIn("-std=c11", data["meta"]["compilerArgs"])
        self.assertNotIn("-DCONFIG_ONLY=1", data["meta"]["compilerArgs"])
        self.assertEqual(data["meta"]["referenceCoverage"]["parsed"], 1)
        _, changed = self.result(
            self.cli(
                "--config",
                str(self.path),
                "--json",
                "--header",
                "api/other.h",
                "--no-references",
            )
        )
        self.assertEqual([r["name"] for r in changed["records"]], ["Other"])
        self.assertEqual(changed["references"], {})

    def test_cli_paths_are_cwd_relative_and_source_override_rebases_headers(self):
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        alternate = elsewhere / "project"
        alternate.mkdir()
        (alternate / "standalone.h").write_text("struct Standalone { int x; };\n")
        process = self.cli(
            "--config",
            str(self.path),
            "project",
            "--output",
            "out",
            "--header",
            "standalone.h",
            "--no-references",
            "--json",
            cwd=elsewhere,
        )
        # Source-relative includes and license must also be replaced when changing projects.
        self.assertEqual(process.returncode, 2)
        configured = {
            **self.config,
            "include_dirs": [],
            "license": None,
        }
        process = self.cli(
            "--config",
            "-",
            "project",
            "--output",
            "out",
            "--header",
            "standalone.h",
            "--no-references",
            "--json",
            stdin=json.dumps(configured),
            cwd=elsewhere,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(
            json.loads(process.stdout)["output"], str(elsewhere / "out/example")
        )
        self.assertFalse((elsewhere / "out/example/LICENSE.txt").exists())

    def test_extra_clang_args_and_overlapping_reference_globs(self):
        _, data = self.result(
            self.cli(
                "--config",
                str(self.path),
                "--json",
                "--clang-arg=-DCOUNT=5",
                "--reference-glob",
                "**/*.c",
                "--reference-glob",
                "lib/use.c",
            )
        )
        self.assertEqual(data["records"][0]["fields"][0]["size"], 20)
        self.assertEqual(data["meta"]["referenceCoverage"]["total"], 1)
        self.assertEqual(sum(map(len, data["references"].values())), 1)
        self.assertEqual(data["meta"]["compilerArgs"][-1], "-DCOUNT=5")

    def test_json_empty_lists_clear_optional_selections(self):
        configured = {
            **self.config,
            "reference_globs": [],
            "license": None,
        }
        result, _ = self.result(
            self.cli("--config", "-", "--json", stdin=json.dumps(configured))
        )
        self.assertEqual(result["referenceCoverage"]["total"], 0)
        self.assertFalse((self.base / "result/example/LICENSE.txt").exists())

    def test_default_reference_scan_supports_header_only_projects(self):
        (self.source / "lib/use.c").unlink()
        del self.config["reference_globs"]
        self.path.write_text(json.dumps(self.config))
        result, _ = self.result(self.cli("--config", str(self.path), "--json"))
        self.assertEqual(result["referenceCoverage"]["total"], 0)

    def test_skipped_references_are_reported_separately_from_success_output(self):
        (self.source / "lib/broken.c").write_text('#include "missing.h"\n')
        process = self.cli("--config", str(self.path))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("1/2 source files", process.stdout)
        self.assertNotIn("Skipped", process.stdout)
        self.assertIn("Skipped lib/broken.c", process.stderr)
        result, _ = self.result(self.cli("--config", str(self.path), "--json"))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            result["referenceCoverage"]["skipped"][0]["file"], "lib/broken.c"
        )

    def test_invalid_inputs_fail_before_creating_output(self):
        cases = [
            ("[]", "JSON object"),
            ('{"id":"a","id":"b"}', "Duplicate"),
            ("{", "Expecting"),
            (json.dumps({**self.config, "typo": True}), "Unknown"),
            (json.dumps({**self.config, "headers": "api/model.h"}), "array"),
            (json.dumps({**self.config, "headers": []}), "required"),
            (json.dumps({**self.config, "references": 1}), "boolean"),
            (json.dumps({**self.config, "id": "../escape"}), "id must"),
            (json.dumps({**self.config, "reference_globs": ["../*.c"]}), "relative"),
            (
                json.dumps({**self.config, "reference_globs": ["absent/*.c"]}),
                "No source",
            ),
            (json.dumps({**self.config, "headers": ["missing.h"]}), "Header"),
            (json.dumps({**self.config, "license": "missing"}), "Input file"),
        ]
        for raw, message in cases:
            with self.subTest(raw=raw):
                process = self.cli("--config", "-", "--json", stdin=raw)
                self.assertEqual(process.returncode, 2, process.stderr)
                self.assertEqual(process.stdout, "")
                error = json.loads(process.stderr)["error"]
                self.assertEqual(error["code"], "invalid_input")
                self.assertIn(message, error["message"])
                self.assertFalse((self.base / "result").exists())

    def test_analysis_failure_has_exit_status_and_no_traceback_or_output(self):
        (self.source / "api/model.h").write_text('#include "missing.h"\n')
        process = self.cli("--config", str(self.path), "--json")
        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stdout, "")
        error = json.loads(process.stderr)["error"]
        self.assertEqual(error["code"], "extraction_failed")
        self.assertIn("Header analysis failed", error["message"])
        self.assertNotIn("Traceback", process.stderr)
        self.assertFalse((self.base / "result").exists())

    def test_help_works_without_clang_and_abbreviations_are_rejected(self):
        help_ = self.cli("--help", no_site=True)
        self.assertEqual(help_.returncode, 0, help_.stderr)
        self.assertIn("--config", help_.stdout)
        self.assertIn("--header", help_.stdout)
        self.assertEqual(help_.stderr, "")
        process = self.cli("--hea", "api/model.h", "--json")
        self.assertEqual(process.returncode, 2)
        self.assertIn(
            "unrecognized arguments", json.loads(process.stderr)["error"]["message"]
        )
        missing = self.cli()
        self.assertEqual(missing.returncode, 2)
        self.assertIn("Example:", missing.stderr)
        self.assertNotIn("Traceback", missing.stderr)

    def test_double_dash_accepts_a_source_name_starting_with_dash(self):
        renamed = self.base / "-project"
        self.source.rename(renamed)
        process = self.cli("--config", str(self.path), "--json", "--", "-project")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout)["types"], 1)

    def test_source_link_settings_survive_generation_and_cli_overrides(self):
        self.config.update(
            source_url_template="https://code.example.org/repo/-/blob/{revision}/{path}#L{line}",
            source_revision="public/v1",
            source_label="Browse code",
            source_link_exclude=["api/model.h", "out/generated/**"],
        )
        self.path.write_text(json.dumps(self.config))
        _, data = self.result(self.cli("--config", str(self.path), "--json"))
        self.assertIn("api/model.h", data["sources"])
        self.assertTrue(any(record["name"] == "Node" for record in data["records"]))
        path = self.base / "result/manifest.json"
        entry = json.loads(path.read_text())["datasets"][0]
        self.assertEqual(
            entry["sourceLink"],
            {
                "urlTemplate": self.config["source_url_template"],
                "revision": "public/v1",
                "label": "Browse code",
                "exclude": ["api/model.h", "out/generated/**"],
            },
        )
        self.result(
            self.cli(
                "--config",
                str(self.path),
                "--json",
                "--source-url-template",
                "https://src.example.org/{path}?rev={revision}",
                "--source-revision",
                "main",
                "--source-label",
                "Read source",
            )
        )
        entry = json.loads(path.read_text())["datasets"][0]
        self.assertEqual(
            entry["sourceLink"],
            {
                "urlTemplate": "https://src.example.org/{path}?rev={revision}",
                "revision": "main",
                "label": "Read source",
                "exclude": ["api/model.h", "out/generated/**"],
            },
        )
        for key in ("source_url_template", "source_revision", "source_label"):
            self.config[key] = None
        self.config["source_link_exclude"] = []
        self.path.write_text(json.dumps(self.config))
        self.result(self.cli("--config", str(self.path), "--json"))
        self.assertNotIn("sourceLink", json.loads(path.read_text())["datasets"][0])

    def test_invalid_source_link_settings_do_not_write_output(self):
        for changes in [
            {"source_revision": "main"},
            {"source_label": "Source"},
            {"source_link_exclude": ["build/**"]},
            {
                "source_url_template": "https://example.org/{path}",
                "source_link_exclude": ["../build/**"],
            },
            {
                "source_url_template": "https://example.org/{path}",
                "source_link_exclude": ["src/*.h"],
            },
            {"source_url_template": "javascript:alert('{path}')"},
            {"source_url_template": "https://example.org/{unknown}/{path}"},
            {"source_url_template": "https://example.org/no-path"},
            {"source_url_template": "https://exa mple.org/{path}"},
        ]:
            with self.subTest(changes=changes):
                result = self.cli(
                    "--config",
                    "-",
                    "--json",
                    stdin=json.dumps({**self.config, **changes}),
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(
                    json.loads(result.stderr)["error"]["code"], "invalid_input"
                )
                self.assertFalse((self.base / "result").exists())

    def test_closed_output_pipe_is_not_a_failure(self):
        process = subprocess.Popen(
            [sys.executable, str(CLI), "--config", str(self.path), "--json"],
            cwd=self.base,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        process.stdout.close()
        errors = process.stderr.read()
        process.stderr.close()
        self.assertEqual(process.wait(timeout=20), 0, errors)
        self.assertEqual(errors, b"")
        self.assertTrue((self.base / "result/example/index.json").is_file())


if __name__ == "__main__":
    unittest.main()
