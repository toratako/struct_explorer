"""Prepare the QEMU x86-64 U-Boot configuration without linking its image."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    subprocess.run(
        ["make", "-C", str(source), f"O={build}", "qemu-x86_64_defconfig", "prepare"],
        check=True,
    )
    # Use the host flags from tools/Makefile; target kernel headers must not
    # shadow the host libc while compiling the bitmap generator.
    logo = build / "tools/bmp_logo"
    logo.parent.mkdir(exist_ok=True)
    subprocess.run(
        [
            "cc",
            "-O2",
            "-include",
            str(source / "include/compiler.h"),
            "-idirafter",
            str(source / "include"),
            "-idirafter",
            str(build / "include"),
            "-I" + str(source / "scripts/dtc/libfdt"),
            "-I" + str(source / "tools"),
            "-DUSE_HOSTCC",
            "-D__KERNEL_STRICT_NAMES",
            "-D_GNU_SOURCE",
            str(source / "tools/bmp_logo.c"),
            "-o",
            str(logo),
        ],
        check=True,
    )
    bitmap = source / "tools/logos/denx.bmp"
    data_option = (
        "--gen-bmp"
        if "CONFIG_VIDEO=y" in (build / ".config").read_text()
        else "--gen-data"
    )
    for option, filename in (
        ("--gen-info", "bmp_logo.h"),
        (data_option, "bmp_logo_data.h"),
    ):
        target = build / "include" / filename
        temporary = target.with_suffix(".tmp")
        with temporary.open("w") as output:
            subprocess.run([str(logo), option, str(bitmap)], stdout=output, check=True)
        temporary.replace(target)
    fragment = build / "struct-explorer.mk"
    fragment.write_text(
        ".PHONY: struct-explorer-dirs\nstruct-explorer-dirs:\n"
        "\t$(file >struct-explorer-dirs.txt,$(u-boot-dirs))\n\t@:\n"
    )
    make = [
        "make",
        "-C",
        str(build),
        "-f",
        str(source / "Makefile"),
        f"KBUILD_SRC={source}",
    ]
    subprocess.run([*make, "-f", str(fragment), "struct-explorer-dirs"], check=True)
    directories = [
        d
        for d in (build / "struct-explorer-dirs.txt").read_text().split()
        if d not in ("test", "tools", "examples")
    ]

    def capture(files=()):
        result = subprocess.run(
            [
                *make,
                "-nkw",
                "-j1",
                *(a for f in files for a in ("-W", f)),
                *directories,
            ],
            capture_output=True,
            text=True,
        )
        log = build / "compile_commands.make.log"
        log.write_text(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(f"U-Boot object command capture failed; see {log}")
        try:
            return parse_log(result.stdout, build)
        except ValueError as error:
            if str(error) != "No compiler commands found in Make output":
                raise
            return []

    initial = capture()
    compiled = build / "struct-explorer-built-commands.json"
    subprocess.run(
        [
            sys.executable,
            str(source / "scripts/gen_compile_commands.py"),
            "-d",
            str(build),
            "-o",
            str(compiled),
        ],
        check=True,
    )
    files = sorted(
        {
            c["file"]
            for c in [*initial, *json.loads(compiled.read_text())]
            if c["file"].endswith(".c")
        }
    )
    commands = capture(files)
    if not commands:
        raise ValueError("No U-Boot compiler commands were captured")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} U-Boot compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
