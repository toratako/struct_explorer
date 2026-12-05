"""Generate Varnish interfaces and capture compilation without linking programs."""

import argparse
import json
import subprocess
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    helper = build / "struct-explorer-objects.mk"
    helper.write_text(
        "struct_explorer_objects := $(foreach var,$(filter %_OBJECTS,$(.VARIABLES)),$($(var)))\n"
        ".PHONY: struct-explorer-objects struct-explorer-generated struct-explorer-force\n"
        "struct-explorer-force:\n"
        "$(struct_explorer_objects): struct-explorer-force\n"
        "struct-explorer-objects: $(struct_explorer_objects)\n"
        "struct-explorer-generated: $(BUILT_SOURCES)\n"
    )
    for relative in ("include", "lib/libvsc", "vmod"):
        subprocess.run(
            [
                "make",
                "-C",
                str(build / relative),
                "-f",
                "Makefile",
                "-f",
                str(helper),
                "struct-explorer-generated",
            ],
            check=True,
        )
    interfaces = [
        "vcc_" + path.stem.removeprefix("vmod_") + "_if.c"
        for path in (source / "vmod").glob("vmod_*.vcc")
    ]
    subprocess.run(["make", "-C", str(build / "vmod"), *interfaces], check=True)
    for directory, targets in (
        ("bin/varnishd", ["builtin_vcl.c", "vhp_hufdec.h"]),
        ("lib/libvarnishapi", ["vxp_tokens.h", "vxp_fixed_token.c"]),
    ):
        subprocess.run(["make", "-C", str(build / directory), *targets], check=True)
    commands = []
    for makefile in sorted(build.rglob("Makefile")):
        if "_OBJECTS =" not in makefile.read_text():
            continue
        directory = makefile.parent
        result = subprocess.run(
            [
                "make",
                "-nkw",
                "-j1",
                "-f",
                "Makefile",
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
                f"Object command capture failed in {directory}: {result.stderr}"
            )
        try:
            commands.extend(parse_log(result.stdout, directory))
        except ValueError as error:
            if str(error) != "No compiler commands found in Make output":
                raise
    if not commands:
        raise ValueError("No Varnish compilation commands found")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} Varnish compilation commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
