"""Capture every configured NVIDIA RM source, including already built objects."""

import argparse
import json
import subprocess
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    directory = source / "src/nvidia"
    fragment = build / "struct-explorer-capture.mk"
    sources = build / "struct-explorer-sources.txt"
    objects = build / "struct-explorer-objects.txt"
    # The build identity contains only two char-string declarations. Generating
    # it normally compiles the entire driver merely to refresh its timestamp.
    fragment.write_text(
        "struct_explorer_sources := $(filter %.c %.cc %.cpp,$(filter-out $(NVIDSTRING),$(ALL_SRCS)))\n"
        ".PHONY: struct-explorer-capture\n"
        "struct-explorer-capture:\n"
        f"\t$(file >{sources},$(struct_explorer_sources))\n"
        f"\t$(file >{objects},$(call BUILD_OBJECT_LIST,$(struct_explorer_sources)))\n"
        "\t@:\n"
    )
    make = ["make", "-C", str(directory), "TARGET_ARCH=x86_64"]
    subprocess.run(
        [*make, "-f", "Makefile", "-f", str(fragment), "struct-explorer-capture"],
        check=True,
    )
    files = sources.read_text().split()
    targets = objects.read_text().split()
    result = subprocess.run(
        [*make, "-nkw", "-j1", *(a for f in files for a in ("-W", f)), *targets],
        capture_output=True,
        text=True,
    )
    log = build / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"RM object command capture failed; see {log}")
    commands = parse_log(result.stdout, directory)
    expected = {str((directory / f).resolve()) for f in files}
    if expected != {c["file"] for c in commands}:
        raise ValueError("Captured RM sources differ from the configured source list")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} NVIDIA compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
