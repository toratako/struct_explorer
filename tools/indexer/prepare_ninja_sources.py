"""Build configured Ninja source/header generators before AST extraction."""

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.selection import matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-source", type=Path, action="append", default=[])
    parser.add_argument(
        "--target", action="append", help="configured application target (default: all)"
    )
    args = parser.parse_args()
    if bool(args.source) != bool(args.profile):
        parser.error("--source and --profile must be used together")
    if args.skip_source and not args.profile:
        parser.error("--skip-source requires --source and --profile")
    build = args.build.resolve()
    ninja = ["ninja", "-C", str(build)]
    if args.manifest:
        ninja += ["-f", str(args.manifest.resolve())]
    lines = subprocess.check_output(
        [*ninja, "-t", "targets", "all"], text=True
    ).splitlines()
    roots = args.target or ["all"]
    skipped_sources = {(build / path).resolve() for path in args.skip_source}
    if args.profile:
        configured = set(
            subprocess.check_output(
                [*ninja, "-t", "inputs", *roots], text=True
            ).splitlines()
        )
        source = args.source.resolve()
        profile = json.loads(args.profile.read_text())
        for path in skipped_sources:
            relative = (
                path.relative_to(source).as_posix()
                if path.is_relative_to(source)
                else "@build/" + path.relative_to(build).as_posix()
            )
            if path.suffix not in (".c", ".cc", ".cpp", ".cxx") or (
                matches(relative, profile.get("source_globs", ["**/*"]))
                and not matches(relative, profile.get("exclude_globs", []))
            ):
                raise ValueError(
                    f"Only nonproject generated sources may be skipped: {path}"
                )
        outputs = {
            (build / line.rpartition(": ")[0]).resolve(): line.rpartition(": ")[0]
            for line in lines
        }
        roots = []
        for command in json.loads((build / "compile_commands.json").read_text()):
            directory = Path(command["directory"])
            file = (directory / command["file"]).resolve()
            if file.is_relative_to(source):
                relative = file.relative_to(source).as_posix()
                if not matches(
                    relative, profile.get("source_globs", ["**/*"])
                ) or matches(relative, profile.get("exclude_globs", [])):
                    continue
            elif not file.is_relative_to(build):
                continue
            argv = command.get("arguments") or shlex.split(command["command"])
            output = command.get("output")
            if not output and "-o" in argv:
                output = argv[argv.index("-o") + 1]
            if not output:
                raise ValueError(f"Missing compiler output: {file}")
            target = outputs.get((directory / output).resolve())
            if target and target in configured:
                roots.append(target)
        if not roots:
            raise ValueError("No configured object targets match the profile")
    required = set()
    # Avoid argv limits for large browsers, and retain the exact dependency
    # graph of every selected object, including its native code generators.
    for start in range(0, len(roots), 500):
        required.update(
            subprocess.check_output(
                [
                    *ninja,
                    "-t",
                    "inputs",
                    *roots[start : start + 500],
                ],
                text=True,
            ).splitlines()
        )
    targets = []
    for line in lines:
        target, _, rule = line.rpartition(": ")
        if (
            target in required
            and rule != "phony"
            and Path(target).suffix
            in (
                ".c",
                ".h",
                ".cc",
                ".cpp",
                ".hpp",
                ".hh",
                ".hxx",
                ".cxx",
                ".ipp",
                ".inl",
                ".tcc",
                ".inc",
            )
            and (
                not skipped_sources or (build / target).resolve() not in skipped_sources
            )
        ):
            targets.append(target)
    if targets:
        subprocess.run(
            [*ninja, *(["-n"] if args.dry_run else []), "-j4", *targets],
            env={**os.environ, "CCACHE_DISABLE": "1"},
            check=True,
        )


if __name__ == "__main__":
    main()
