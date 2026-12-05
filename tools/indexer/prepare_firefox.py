"""Capture Firefox's actual unified inputs, retaining unused exported headers."""

import argparse
import json
import re
import shlex
from pathlib import Path


def prepare(source, build, profile, header_contexts=()):
    database = build / "compile_commands.json"
    entries = json.loads(database.read_text())
    config = json.loads(profile.read_text())
    # CompileDB also synthesizes editor commands for EXPORTS and local headers.
    # Headers are analyzed once through their real includers, or by the
    # indexer's existing supplemental-header pass when otherwise unused.
    headers = {
        path.resolve()
        for pattern in config["header_globs"]
        for path in source.glob(pattern)
        if path.is_file()
    }
    sources = []
    editor_headers = []
    requested_headers = {(source / path).resolve() for path in header_contexts}
    selected_headers = set()
    unit_origins = []
    seen = set()
    inputs = {}
    test_contexts = []
    for entry in entries:
        directory = Path(entry["directory"])
        file = (directory / entry["file"]).resolve()
        if directory.is_relative_to(build) and {
            "test",
            "tests",
            "gtest",
            "gtests",
            "unittest",
            "ffi-gtest",
            "fuzztest",
            "fuzzing",
        }.intersection(directory.relative_to(build).parts):
            test_contexts.append(str(file))
            continue
        if file.suffix in (".h", ".hh", ".hpp"):
            editor_headers.append(file)
            if file in requested_headers:
                sources.append(entry)
                selected_headers.add(file)
            continue
        arguments = entry.get("arguments") or shlex.split(entry["command"])
        unified = {
            (directory / argument).resolve()
            for argument in arguments
            if not argument.startswith("-")
            and Path(argument).name.startswith("Unified_")
            and Path(argument).suffix in (".c", ".cc", ".cpp", ".cxx")
        }
        if len(unified) > 1:
            raise ValueError(f"Multiple unified inputs for {file}: {unified}")
        unit = next(iter(unified), file)
        if unit != file:
            unit_origins.append((file, unit))
        if unified and unit != file:
            if unit not in inputs:
                inputs[unit] = {
                    (unit.parent / name).resolve()
                    for name in re.findall(
                        r'^#include "([^"]+)"', unit.read_text(), re.M
                    )
                }
            if file not in inputs[unit]:
                raise ValueError(f"Unified input {unit} does not include {file}")
        key = (str(directory), str(unit), tuple(arguments))
        if key not in seen:
            seen.add(key)
            sources.append({**entry, "file": str(unit)})
    # Check ownership with the same rules as extraction. A new build export
    # must never silently disappear when the profile's header list gets stale.
    from tools.indexer.config import resolve_config
    from tools.indexer.selection import belongs_to_project, matches

    resolved = resolve_config(
        {"source": str(source), "compilation_database": str(database)},
        config,
        profile.parent,
    )
    for original, unit in unit_origins:
        if (
            original.is_relative_to(source)
            and belongs_to_project(original.relative_to(source).as_posix(), resolved)
            and not (
                unit.is_relative_to(source)
                and belongs_to_project(unit.relative_to(source).as_posix(), resolved)
            )
        ):
            raise ValueError(
                f"Own source {original} has an excluded unified input: {unit}"
            )
    missing = [
        str(file.relative_to(source))
        for file in editor_headers
        if file.is_relative_to(source)
        and belongs_to_project(file.relative_to(source).as_posix(), resolved)
        and file not in headers
    ]
    if missing:
        raise ValueError(f"Profile omits declared Firefox headers: {missing}")
    if requested_headers - selected_headers:
        raise ValueError(
            f"No backend context for headers: {sorted(map(str, requested_headers - selected_headers))}"
        )
    for unit, files in inputs.items():
        if not unit.is_relative_to(source):
            continue
        relative = unit.relative_to(source).as_posix()
        if (
            belongs_to_project(relative, resolved)
            and any(
                file.is_relative_to(source)
                and matches(
                    file.relative_to(source).as_posix(), resolved.reference_globs
                )
                for file in files
            )
            and not matches(relative, resolved.reference_globs)
        ):
            raise ValueError(f"Reference scope must include unified input: {relative}")
    output = build / "compile_commands.struct-explorer.json"
    output.write_text(json.dumps(sources, indent=2) + "\n")
    (build / "struct-explorer-unified-inputs.json").write_text(
        json.dumps(
            {str(unit): sorted(map(str, files)) for unit, files in inputs.items()},
            indent=2,
        )
        + "\n"
    )
    print(
        f"{len(sources)} native commands; {len(editor_headers)} editor header entries; "
        f"{len(test_contexts)} test-context commands excluded"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("build", type=Path)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument(
        "--header-context",
        action="append",
        default=[],
        help="use the backend's exact flags for this otherwise-unused header",
    )
    args = parser.parse_args()
    prepare(
        args.source.resolve(),
        args.build.resolve(),
        args.profile.resolve(),
        args.header_context,
    )


if __name__ == "__main__":
    # Direct preparation commands run independently of the caller's cwd.
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    main()
