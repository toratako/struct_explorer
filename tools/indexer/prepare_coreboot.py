"""Prepare QEMU x86-64 RAMSTAGE types without linking a firmware image."""

import argparse
import json
import os
import subprocess
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    relative_build = Path(os.path.relpath(build, source))
    if not (source / "3rdparty/vboot/firmware/2lib/include/2api.h").is_file():
        subprocess.run(
            [
                "git",
                "-C",
                str(source),
                "submodule",
                "update",
                "--init",
                "3rdparty/vboot",
            ],
            check=True,
        )
    make = [
        "make",
        "-C",
        str(source),
        f"obj={relative_build}",
        f"DOTCONFIG={build}/.config",
        "CONFIG_ANY_TOOLCHAIN=y",
    ]
    subprocess.run([*make, "olddefconfig"], check=True)
    subprocess.run(
        [
            *make,
            str(relative_build / "config.h"),
            str(relative_build / "fmap_config.h"),
            str(relative_build / "static.h"),
            str(relative_build / "build.h"),
            str(relative_build / "ramstage/cpu/x86/smm_start32_offset.h"),
        ],
        check=True,
    )
    # Request only RAMSTAGE: the final ROM also needs a separately built payload.
    result = subprocess.run(
        [*make, "-nkw", "-j1", str(relative_build / "cbfs/fallback/ramstage.elf")],
        capture_output=True,
        text=True,
    )
    log = build / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"RAMSTAGE command capture failed; see {log}")
    commands = parse_log(result.stdout, source)
    missing = [c["file"] for c in commands if not Path(c["file"]).is_file()]
    if missing:
        raise ValueError(f"Build sources are missing: {missing}")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} coreboot compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
