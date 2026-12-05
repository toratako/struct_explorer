"""Prepare Xen's native toolstack and capture it with the completed hypervisor."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.capture_make import parse_log
from tools.indexer.capture_objects import completed_commands


def make_extra(directory, content, target):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".mk") as extra:
        extra.write(content)
        extra.flush()
        return subprocess.check_output(
            [
                "make",
                "--no-print-directory",
                "-f",
                "Makefile",
                "-f",
                extra.name,
                "PYTHON=/usr/bin/python3",
                target,
            ],
            cwd=directory,
            text=True,
        )


def toolstack_commands(source):
    directory = source / "tools"
    subprocess.run(["make", "-C", str(directory / "include")], check=True)
    text = make_extra(
        directory,
        ".PHONY: struct-explorer-subdirs\nstruct-explorer-subdirs:\n"
        "\t@echo STRUCT_EXPLORER_SUBDIRS=$(SUBDIRS-y)\n",
        "struct-explorer-subdirs",
    )
    subdirs = next(
        line.removeprefix("STRUCT_EXPLORER_SUBDIRS=").split()
        for line in text.splitlines()
        if line.startswith("STRUCT_EXPLORER_SUBDIRS=")
    )
    # QEMU and firmware dependencies are separate projects. hvmloader itself
    # is Xen code and is built below. Go bindings have no C/C++ declarations.
    excluded = {"qemu-xen-dir", "firmware", "fuzz", "examples", "tests", "golang"}
    for subdir in subdirs:
        if subdir not in excluded:
            subprocess.run(
                [
                    "make",
                    "-C",
                    str(directory),
                    "-j4",
                    "PYTHON=/usr/bin/python3",
                    "subdir-all-" + subdir,
                ],
                check=True,
            )
    subprocess.run(
        ["make", "-C", str(directory / "firmware/hvmloader"), "-j4"], check=True
    )
    commands = completed_commands(directory)
    for subdir in ("python", "pygrub"):
        if subdir in subdirs:
            text = make_extra(
                directory / subdir,
                ".PHONY: struct-explorer-python\nstruct-explorer-python:\n"
                "\t$(setup.py) build_ext --force\n",
                "struct-explorer-python",
            )
            commands.extend(parse_log(text, directory / subdir))
    return commands


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    commands = []
    for path in sorted((source / "xen").rglob("*.cmd")):
        text = "\n".join(
            line.split(":=", 1)[1]
            for line in path.read_text().splitlines()
            if line.startswith("cmd_") and ":=" in line
        )
        if not text:
            continue
        try:
            commands.extend(parse_log(text, source / "xen"))
        except ValueError as error:
            if str(error) != "No compiler commands found in Make output":
                raise
    if not commands:
        raise ValueError("No completed Xen compiler commands found")
    commands.extend(toolstack_commands(source))
    output = source / "compile_commands.all.json"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(commands, indent=2) + "\n")
    temporary.replace(output)


if __name__ == "__main__":
    main()
