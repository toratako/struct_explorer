"""Generate an OpenBSD kernel source list and headers without building the kernel."""

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path


def run(argv, cwd):
    subprocess.run([str(arg) for arg in argv], cwd=cwd, check=True)


def configure(source, build, architecture, configuration):
    source, build = source.resolve(), build.resolve()
    build.mkdir(parents=True, exist_ok=True)
    upstream = source / "usr.sbin/config"
    if sys.platform.startswith("openbsd"):
        executable = Path("/usr/sbin/config")
    else:
        tool = build / "config-tool"
        tool.mkdir(exist_ok=True)
        # Only the host configuration utility uses these libc adapters. Kernel
        # declarations are always parsed with the original OpenBSD headers.
        compat = tool / "compat.h"
        compat.write_text(
            "#define _GNU_SOURCE 1\n"
            "#include <sys/types.h>\n#include <sys/sysmacros.h>\n"
            "#include <bsd/stdlib.h>\n#include <bsd/string.h>\n#include <bsd/err.h>\n"
            "#define __dead __attribute__((noreturn))\n"
            "#define __printflike(a,b) __attribute__((format(printf,a,b)))\n"
            "#define __unused __attribute__((unused))\n"
            "#define pledge(promises, paths) 0\n"
        )
        run(["bison", "-d", "-o", tool / "gram.c", upstream / "gram.y"], tool)
        run(["flex", "-o", tool / "scan.c", upstream / "scan.l"], tool)
        executable = tool / "config"
        units = (
            "files hash main mkheaders mkioconf mkmakefile mkswap pack sem util".split()
        )
        run(
            [
                "cc",
                "-std=gnu11",
                "-D_GNU_SOURCE",
                "-DMAKE_BOOTSTRAP",
                "-include",
                compat,
                f"-I{upstream}",
                f"-I{tool}",
                *(upstream / f"{name}.c" for name in units),
                tool / "gram.c",
                tool / "scan.c",
                "-lbsd",
                "-o",
                executable,
            ],
            tool,
        )
    directory = source / "sys/arch" / architecture / "conf"
    run(
        [executable, "-b", build, "-s", source / "sys", directory / configuration],
        directory,
    )
    text = (build / "Makefile").read_text().replace("\\\n", " ")

    def values(name):
        match = re.search(rf"^{re.escape(name)}\s*=\s*(.*)$", text, re.MULTILINE)
        if not match:
            raise ValueError(f"Generated Makefile has no {name}")
        return [
            word.replace("${.OBJDIR}", str(build))
            .replace("${S}", str(source / "sys"))
            .replace("$S", str(source / "sys"))
            for word in shlex.split(match[1])
        ]

    resource = subprocess.check_output(
        ["clang", "-print-resource-dir"], text=True
    ).strip()
    target = {"amd64": "x86_64", "arm64": "aarch64"}.get(architecture, architecture)
    arguments = [
        "clang",
        f"--target={target}-unknown-openbsd",
        "-std=gnu11",
        "-ffreestanding",
        "-fno-pic",
        "-fno-pie",
        "-D_KERNEL",
        *values("INCLUDES"),
        *values("IDENT"),
        *values("PARAM"),
        "-isystem",
        str(Path(resource) / "include"),
    ]
    if architecture == "amd64":
        arguments.append("-mno-red-zone")
    files = [(build / name).resolve() for name in values("CFILES")]
    files.extend(build.glob("*.c"))
    commands = []
    for file in sorted(set(files)):
        if not file.is_file():
            raise ValueError(f"Configured kernel source is missing: {file}")
        commands.append(
            {
                "directory": str(build),
                "file": str(file),
                "arguments": [*arguments, "-c", str(file)],
            }
        )
    database = build / "compile_commands.json"
    database.write_text(json.dumps(commands, indent=2) + "\n")
    print(json.dumps({"files": len(commands), "database": str(database)}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--architecture", default="amd64")
    parser.add_argument("--configuration", default="GENERIC")
    args = parser.parse_args()
    configure(args.source, args.build, args.architecture, args.configuration)


if __name__ == "__main__":
    main()
