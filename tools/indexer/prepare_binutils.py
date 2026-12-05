"""Record the completed native Binutils/GDB build and compiler dialects."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.capture_objects import completed_commands


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    build = source / "build"
    # sysinfo.c is a generated intermediate that Make may remove after linking.
    subprocess.run(["make", "-C", str(build / "binutils"), "sysinfo.c"], check=True)
    # The gprofng parent passes JNI includes and preprocessor flags through
    # AM_MAKEFLAGS; invoking a completed subdirectory alone otherwise loses them.
    with tempfile.NamedTemporaryFile(mode="w", suffix=".mk") as extra:
        extra.write(
            ".PHONY: struct-explorer-flags\nstruct-explorer-flags:\n"
            "\t@printf '%s\\n' $(AM_MAKEFLAGS)\n"
        )
        extra.flush()
        flags = subprocess.check_output(
            [
                "make",
                "-s",
                "--no-print-directory",
                "-f",
                "Makefile",
                "-f",
                extra.name,
                "struct-explorer-flags",
            ],
            cwd=build / "gprofng",
            text=True,
        ).splitlines()
    commands = completed_commands(
        build,
        lambda directory: flags if directory.is_relative_to(build / "gprofng") else [],
    )
    # configure used the host C compiler. Probe it during explicit preparation,
    # never execute compiler paths supplied by an input compilation database.
    macros = subprocess.check_output(
        ["cc", "-dM", "-E", "-x", "c", "-"], input="", text=True
    )
    version = next(
        (
            int(line.split()[2].rstrip("L"))
            for line in macros.splitlines()
            if line.startswith("#define __STDC_VERSION__ ")
        ),
        0,
    )
    standard = next(
        (
            name
            for minimum, name in [
                (202311, "gnu23"),
                (201710, "gnu17"),
                (201112, "gnu11"),
                (199901, "gnu99"),
            ]
            if version >= minimum
        ),
        "gnu89",
    )
    cpp_macros = subprocess.check_output(
        ["c++", "-dM", "-E", "-x", "c++", "-"], input="", text=True
    )
    cpp_version = next(
        int(line.split()[2].rstrip("L"))
        for line in cpp_macros.splitlines()
        if line.startswith("#define __cplusplus ")
    )
    cpp_standard = next(
        (
            name
            for minimum, name in [
                (202302, "gnu++23"),
                (202002, "gnu++20"),
                (201703, "gnu++17"),
                (201402, "gnu++14"),
                (201103, "gnu++11"),
            ]
            if cpp_version >= minimum
        ),
        "gnu++98",
    )
    for command in commands:
        argv = command["arguments"]
        cpp = "++" in argv[0] or any(
            "++" in (argv[i + 1] if arg == "-x" else arg[2:])
            for i, arg in enumerate(argv)
            if arg.startswith("-x") and (arg != "-x" or i + 1 < len(argv))
        )
        if (cpp or Path(command["file"]).suffix == ".c") and not any(
            a == "-ansi" or a.startswith("-std=") for a in argv
        ):
            argv.append("-std=" + (cpp_standard if cpp else standard))
    # This legacy public API redeclares weak functions with K&R prototypes;
    # its supported pre-C23 C context preserves the actual Lineno structure.
    directory = build / "struct-explorer"
    directory.mkdir(exist_ok=True)
    wrapper = directory / "collector-api.c"
    wrapper.write_text('#include "libcollector.h"\n')
    commands.append(
        {
            "directory": str(source),
            "file": str(wrapper),
            "arguments": [
                "cc",
                "-std=gnu17",
                "-I" + str(source / "include"),
                "-c",
                str(wrapper),
            ],
        }
    )
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")


if __name__ == "__main__":
    main()
