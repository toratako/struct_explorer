"""Prepare Ruby sources and capture core, encoding and non-test extension commands."""

import argparse
import json
import re
import subprocess
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    if source != build:
        raise ValueError("This Ruby profile uses an in-source build")
    if not (source / "Makefile").is_file():
        if not (source / "configure").is_file():
            subprocess.run([str(source / "autogen.sh")], cwd=source, check=True)
        subprocess.run([str(source / "configure")], cwd=source, check=True)
    subprocess.run(
        ["make", "-j3", "common-srcs", "enc.mk", "encdb.h", "transdb.h", "exts.mk"],
        cwd=source,
        check=True,
    )
    helper = build / "struct-explorer-objects.mk"
    helper.write_text(
        "struct_explorer_objects := $(OBJS) $(MAINOBJ) $(ENCOBJS) $(TRANSOBJS)\n"
        ".PHONY: struct-explorer-objects struct-explorer-force\n"
        "struct-explorer-force:\n"
        "$(struct_explorer_objects): struct-explorer-force\n"
        "struct-explorer-objects: $(struct_explorer_objects)\n"
    )
    match = re.search(
        r"^extensions = (.*?)(?=\n[^ \t])",
        (source / "exts.mk").read_text(),
        re.M | re.S,
    )
    if not match:
        raise ValueError("Configured extension list is missing from exts.mk")
    directories = [(source, "GNUmakefile"), (source, "enc.mk")]
    for name in match[1].replace("\\\n", " ").split():
        if name.startswith("ext/") and not name.startswith("ext/-test-"):
            directories.append((source / name, "Makefile"))
    commands = []
    for directory, makefile in directories:
        result = subprocess.run(
            [
                "make",
                "-nkw",
                "-j1",
                "-f",
                makefile,
                "-f",
                str(helper),
                "struct-explorer-objects",
            ],
            cwd=directory,
            capture_output=True,
            text=True,
        )
        if result.returncode:
            raise RuntimeError(
                f"Command capture failed in {directory}: {result.stderr}"
            )
        try:
            commands.extend(parse_log(result.stdout, directory.resolve()))
        except ValueError as error:
            if str(error) != "No compiler commands found in Make output":
                raise
    if not commands:
        raise ValueError("No Ruby compilation commands found")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
