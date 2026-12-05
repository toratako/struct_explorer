"""Prepare generated x86 kernel declarations without building the kernel image."""

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    if not (build / ".config").is_file():
        subprocess.run(
            ["make", "-C", str(source), f"O={build}", "x86_64_defconfig", "prepare"],
            check=True,
        )
    subprocess.run(
        [
            "make",
            "-C",
            str(source),
            f"O={build}",
            "olddefconfig",
            "prepare",
            "modules_prepare",
        ],
        check=True,
    )
    common = [
        "make",
        "-C",
        str(build),
        "-f",
        str(source / "scripts/Makefile.build"),
        f"srctree={source}",
        f"srcroot={source}",
        f"VPATH={source}",
        "objtree=.",
        "building_out_of_srctree=1",
        f"abs_objtree={build}",
        "HOSTCC=cc",
        "HOSTCXX=c++",
        "CONFIG_SHELL=/bin/sh",
        "AWK=awk",
        "PYTHON3=python3",
    ]
    targets = {
        "scripts": ["asn1_compiler"],
        "security/selinux": ["flask.h"],
        "crypto": ["rsapubkey.asn1.c", "rsaprivkey.asn1.c"],
        "crypto/asymmetric_keys": ["x509.asn1.c", "x509_akid.asn1.c", "pkcs7.asn1.c"],
        "lib/crc": ["crc32table.h"],
        "lib": ["oid_registry_data.c"],
        "arch/x86/lib": ["inat-tables.c"],
        "arch/x86/kernel/cpu": ["capflags.c"],
        "drivers/scsi": ["scsi_devinfo_tbl.c"],
        "net/wireless": ["shipped-certs.c"],
        "drivers/tty/vt": [
            "defkeymap.c",
            "consolemap_deftbl.c",
            "ucs_width_table.h",
            "ucs_recompose_table.h",
            "ucs_fallback_table.h",
        ],
        "init": ["utsversion-tmp.h"],
    }
    for directory, files in targets.items():
        subprocess.run(
            [*common, f"obj={directory}", *(f"{directory}/{name}" for name in files)],
            check=True,
        )
    subprocess.run(
        ["make", "-C", str(source), f"O={build}", "arch/x86/entry/vdso/"], check=True
    )
    subprocess.run(["make", "-C", str(source), f"O={build}", "usr/"], check=True)

    def capture(files=()):
        result = subprocess.run(
            [
                "make",
                "-C",
                str(source),
                f"O={build}",
                "-nkw",
                "-j1",
                *(a for f in files for a in ("-W", f)),
                ".",
            ],
            capture_output=True,
            text=True,
        )
        log = build / "compile_commands.make.log"
        log.write_text(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(f"Kernel command capture failed; see {log}")
        try:
            return parse_log(result.stdout, source)
        except ValueError as error:
            if str(error) != "No compiler commands found in Make output":
                raise
            return []

    initial = capture()
    compiled = build / "struct-explorer-built-commands.json"
    subprocess.run(
        [
            sys.executable,
            str(source / "scripts/clang-tools/gen_compile_commands.py"),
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
        raise ValueError("No kernel compiler commands were captured")
    compatibility = build / "struct-explorer-clang.h"
    compatibility.write_text(
        "/* Clang rejects forward member references in pointer counted_by.\n"
        " * This bounds annotation does not affect the native field layout. */\n"
        "#include <linux/compiler_types.h>\n"
        "#undef __counted_by_ptr\n#define __counted_by_ptr(member)\n"
    )
    database = build / "compile_commands.json"
    for command in commands:
        file = (Path(command["directory"]) / command["file"]).resolve()
        if not file.is_file() or "__counted_by_ptr(" not in file.read_text(
            errors="replace"
        ):
            continue
        args = command.get("arguments") or shlex.split(command.pop("command"))
        if str(compatibility) not in args:
            args.extend(("-include", str(compatibility)))
        command["arguments"] = args
    database.write_text(json.dumps(commands, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
