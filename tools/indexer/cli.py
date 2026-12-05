#!/usr/bin/env python3
"""Extract C declarations, layouts and direct field references with libclang."""

import argparse
import json
import os
import sys
from pathlib import Path

if not __package__:
    # Keep direct invocation usable from outside the repository.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.config import load_json, resolve_config
from tools.indexer.pipeline import extract as extract

EXAMPLE = "Example: cli.py ./project --id example --label Example --header include/types.h -I include"


class Parser(argparse.ArgumentParser):
    output_json = False

    def error(self, message):
        if self.output_json:
            self.exit(
                2,
                json.dumps({"error": {"code": "invalid_input", "message": message}})
                + "\n",
            )
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {message}\n{EXAMPLE}\n")


def parser():
    p = Parser(
        description=__doc__,
        allow_abbrev=False,
        argument_default=argparse.SUPPRESS,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            f"{EXAMPLE}\n"
            "File:    cli.py --config project.json\n"
            "Stdin:   cli.py --config - < project.json\n\n"
            "CLI values replace JSON values, including whole lists.\n"
            "Headers, translation units, include directories, license and globs are source-relative.\n"
            "JSON source/output/abi/annotations paths are configuration-relative;\n"
            "CLI paths and stdin JSON use the working directory.\n"
            "See README.md for the JSON keys and exit statuses."
        ),
    )
    p.add_argument("source", nargs="?", help="source directory (or JSON source)")
    p.add_argument(
        "--config", metavar="FILE", help="read project JSON; '-' reads stdin"
    )
    p.add_argument("--id", help="dataset identifier and output directory name")
    p.add_argument("--label", help="dataset label")
    p.add_argument(
        "--output", metavar="DIR", help="snapshot directory (default: public/data)"
    )
    p.add_argument(
        "--header",
        dest="headers",
        action="append",
        metavar="FILE",
        help="entry header; repeatable; also supplies prerequisites when analyzing unused headers",
    )
    p.add_argument(
        "--translation-unit",
        dest="translation_units",
        action="append",
        metavar="FILE",
        help="extract types from a separately parsed source file; repeatable; uses the same compiler arguments as headers",
    )
    p.add_argument(
        "--translation-unit-glob",
        dest="translation_unit_globs",
        action="append",
        metavar="GLOB",
        help="extract matching source files with the profile's compiler arguments; repeatable",
    )
    p.add_argument(
        "--header-glob",
        dest="header_globs",
        action="append",
        metavar="GLOB",
        help="also analyze matching headers not included by the source files; repeatable",
    )
    p.add_argument(
        "--source-glob",
        dest="source_globs",
        action="append",
        metavar="GLOB",
        help="collect project files and declarations matching this pattern; repeatable (default: **/*)",
    )
    p.add_argument(
        "--exclude-glob",
        dest="exclude_globs",
        action="append",
        metavar="GLOB",
        help="exclude matching source files and declarations from collection; their headers remain readable; repeatable",
    )
    p.add_argument(
        "--compilation-database",
        metavar="FILE",
        help="extract all C/C++ build commands from source-relative compile_commands.json; replaces manual file/compiler selection",
    )
    p.add_argument(
        "--prepare",
        action="store_true",
        help="run the profile's build recipe before analysis",
    )
    p.add_argument(
        "--build-dir",
        metavar="DIR",
        help="override the recipe build directory, including an out-of-tree build",
    )
    p.add_argument(
        "--jobs",
        type=int,
        metavar="N",
        help="parallel source parsers (default: up to 4)",
    )
    p.add_argument(
        "--cache-dir",
        metavar="DIR",
        help="reuse parsed sources while their source/include dependencies are unchanged",
    )
    p.add_argument(
        "--allow-partial",
        action="store_true",
        help="write incomplete analysis instead of preserving the previous output; exits 1 if any command fails",
    )
    p.add_argument(
        "-I",
        "--include-dir",
        dest="include_dirs",
        action="append",
        metavar="DIR",
        help="include directory; repeatable",
    )
    p.add_argument(
        "-D",
        "--define",
        dest="defines",
        action="append",
        metavar="NAME[=VALUE]",
        help="preprocessor definition; repeatable",
    )
    p.add_argument("--std", dest="standard", help="C language standard (default: c17)")
    p.add_argument(
        "--target", help="Clang target triple (default: Clang's native target)"
    )
    p.add_argument(
        "--clang-arg",
        dest="clang_args",
        action="append",
        metavar="ARG",
        help="extra Clang argument, appended last; repeatable, e.g. --clang-arg=-fms-extensions",
    )
    p.add_argument(
        "--reference-glob",
        dest="reference_globs",
        action="append",
        metavar="GLOB",
        help="source-relative file pattern; repeatable (default: **/*.c)",
    )
    p.add_argument(
        "--references",
        action=argparse.BooleanOptionalAction,
        help="analyze direct field references (default: enabled)",
    )
    p.add_argument(
        "--license",
        metavar="FILE",
        help="copy this source-relative file to LICENSE.txt (default: none)",
    )
    p.add_argument(
        "--source-url-template",
        help="external HTTP(S) source URL with {path}, {revision} and {line} placeholders",
    )
    p.add_argument(
        "--source-revision",
        help="revision used in source URLs (default: analyzed commit)",
    )
    p.add_argument(
        "--source-label", help="external source link text (default: Open source)"
    )
    p.add_argument(
        "--abi", metavar="ZIP", help="optionally import Intel-format ABI tables"
    )
    p.add_argument(
        "--annotations",
        metavar="FILE",
        help="container relations JSON with source evidence",
    )
    p.add_argument(
        "--abi-scope",
        dest="abi_scopes",
        action="append",
        metavar="NAME",
        help="read JSON/NAME.json from the ABI archive; repeatable, required with --abi",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="emit a JSON result on stdout and JSON errors on stderr",
    )
    p.add_argument(
        "--debug", action="store_true", help="show a traceback for extraction failures"
    )
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = parser()
    options = argv[: argv.index("--")] if "--" in argv else argv
    p.output_json = "--json" in options
    args = vars(p.parse_args(argv))
    output_json = args.pop("json", False)
    debug = args.pop("debug", False)
    config_path = args.pop("config", None)
    configured, directory = {}, Path.cwd()
    try:
        if config_path == "-":
            if sys.stdin.isatty():
                p.error(
                    "--config - expects JSON on stdin; pipe it or use --config FILE"
                )
            configured = load_json(sys.stdin.read())
        elif config_path:
            path = Path(config_path).resolve()
            directory = path.parent
            configured = load_json(path.read_text(encoding="utf-8"))
        config = resolve_config(args, configured, directory)
    except (OSError, ValueError) as error:
        p.error(str(error))
    try:
        report = (
            None
            if output_json
            else lambda message: print(message, file=sys.stderr, flush=True)
        )
        result = extract(config, report)
    except Exception as error:
        if debug:
            raise
        if output_json:
            details = getattr(error, "details", {})
            print(
                json.dumps(
                    {
                        "error": {
                            "code": "extraction_failed",
                            "message": str(error),
                            **details,
                        }
                    }
                ),
                file=sys.stderr,
            )
        else:
            print(f"{p.prog}: error: {error}", file=sys.stderr)
        return 1
    try:
        if output_json:
            print(json.dumps(result, ensure_ascii=False), flush=True)
        else:
            coverage = result["referenceCoverage"]
            print(
                f"{config.label}: {result['types']} types, {result['references']} references, {coverage['parsed']}/{coverage['total']} source files. Wrote {result['output']}",
                flush=True,
            )
    except BrokenPipeError:
        # Avoid a second flush error while Python shuts down after a closed pipe.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        return 0
    return 1 if config.command_analysis and result["status"] == "partial" else 0


if __name__ == "__main__":
    sys.exit(main())
