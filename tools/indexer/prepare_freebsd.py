"""Prepare amd64 GENERIC headers and commands on a Linux build host."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from capture_make import parse_log


def run(args, cwd, **kwargs):
    return subprocess.run([str(a) for a in args], cwd=cwd, check=True, **kwargs)


def host_tools(source, build):
    tool = build / "config-tool"
    tool.mkdir(exist_ok=True)
    compat = tool / "compat.h"
    compat.write_text(
        "#include <bsd/sys/queue.h>\n#include <bsd/string.h>\n"
        "#include <bsd/stdlib.h>\n#include <bsd/unistd.h>\n"
        "#define __dead2 __attribute__((noreturn))\n"
        "#define __unused __attribute__((unused))\n"
        "#define __FBSDID(x)\n#define nitems(x) (sizeof(x)/sizeof((x)[0]))\n"
    )
    directory = source / "usr.sbin/config"
    run(["bison", "-d", "-o", tool / "y.tab.c", directory / "config.y"], tool)
    run(["flex", "-o", tool / "lang.c", directory / "lang.l"], tool)
    header = tool / "y.tab.h"
    header.write_text(
        '#ifdef __cplusplus\nextern "C" {\n#endif\n'
        + header.read_text()
        + "\n#ifdef __cplusplus\n}\n#endif\n"
    )
    (tool / "kernconf.c").write_text(
        "char kernconfstr[] = {"
        + ",".join(map(str, (directory / "kernconf.tmpl").read_bytes()))
        + ",0};\n"
    )
    files = [
        directory / "mkheaders.c",
        tool / "y.tab.c",
        tool / "lang.c",
        tool / "kernconf.c",
        *(directory / name for name in ("main.cc", "mkmakefile.cc", "mkoptions.cc")),
    ]
    objects = []
    for file in files:
        obj = tool / (file.name + ".o")
        run(
            [
                "c++" if file.suffix == ".cc" else "cc",
                "-include",
                compat,
                "-I" + str(tool),
                "-I" + str(directory),
                "-c",
                file,
                "-o",
                obj,
            ],
            tool,
        )
        objects.append(obj)
    run(["c++", *objects, "-lbsd", "-o", tool / "config"], tool)
    run(
        [
            "cc",
            "-std=gnu11",
            "-I/usr/include/tirpc",
            "-include",
            compat,
            *sorted((source / "usr.bin/rpcgen").glob("*.c")),
            "-lbsd",
            "-o",
            tool / "rpcgen",
        ],
        tool,
    )
    run(
        [
            "cc",
            "-std=gnu11",
            "-include",
            compat,
            source / "usr.bin/file2c/file2c.c",
            "-lbsd",
            "-o",
            tool / "file2c",
        ],
        tool,
    )
    # The VDSO scripts look for FreeBSD elfdump's DT_RELSZ/DT_RELASZ labels.
    # Preserve that relocation check when using GNU readelf on the host.
    elfdump = tool / "elfdump"
    elfdump.write_text(
        "#!/usr/bin/env python3\nimport re,subprocess,sys\n"
        'p=subprocess.run(["readelf",*sys.argv[1:]],capture_output=True,text=True)\n'
        'sys.stdout.write(re.sub(r"\\((REL[A-Z]*SZ)\\)", r"DT_\\1", p.stdout))\n'
        "sys.stderr.write(p.stderr)\nsys.exit(p.returncode)\n"
    )
    elfdump.chmod(0o755)
    make_build = build / "bmake-host"
    make_build.mkdir(exist_ok=True)
    run(
        [
            source / "contrib/bmake/configure",
            f"--with-default-sys-path={source}/share/mk",
        ],
        make_build,
    )
    run(["sh", "make-bootstrap.sh"], make_build)
    return tool, make_build / "bmake"


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    tool, bmake = host_tools(source, build)
    run(
        [tool / "config", "-d", build, "-s", source / "sys", "GENERIC"],
        source / "sys/amd64/conf",
    )
    for name, architecture in (("machine", "amd64"), ("x86", "x86"), ("i386", "i386")):
        link = build / name
        if not link.exists():
            link.symlink_to(
                source / "sys" / architecture / "include", target_is_directory=True
            )
    version = (
        subprocess.check_output(["clang", "-dumpversion"], text=True).strip().split(".")
    )
    numbers = [int(v) for v in version] + [0, 0]
    env = {
        **os.environ,
        "PATH": str(tool) + os.pathsep + os.environ["PATH"],
        "MAKE": str(bmake),
    }
    make = [
        bmake,
        "-m",
        source / "share/mk",
        "CC=clang --target=x86_64-unknown-freebsd",
        "COMPILER_TYPE=clang",
        f"COMPILER_VERSION={numbers[0] * 10000 + numbers[1] * 100 + numbers[2]}",
        "LD=ld.lld",
        "NM=llvm-nm",
        "OBJCOPY=llvm-objcopy",
        "ELFDUMP=elfdump",
    ]
    text = (build / "Makefile").read_text().replace("\\\n", " ")
    for name in re.search(r"^MFILES=(.*)$", text, re.M)[1].split():
        run(
            [
                "awk",
                "-f",
                source / "sys/tools/makeobjops.awk",
                name.replace("$S", str(source / "sys")),
                "-c",
                "-h",
            ],
            build,
        )
    for option in ("-p", "-q", "-h", "-c"):
        run(
            [
                "awk",
                "-f",
                source / "sys/tools/vnode_if.awk",
                source / "sys/kern/vnode_if.src",
                option,
            ],
            build,
        )
    prerequisites = subprocess.check_output(
        [str(a) for a in [*make, "-v", "BEFORE_DEPEND"]], cwd=build, env=env, text=True
    ).split()
    headers = [name for name in prerequisites if name.endswith((".h", ".c"))]
    # A failed shell redirection can leave an empty generated header newer than
    # its input. Remove only those generated outputs before asking Make to retry.
    for name in headers:
        path = build / name
        if path.is_file() and path.stat().st_size == 0:
            path.unlink()
    run(
        [
            *make,
            *headers,
            "offset.inc",
            "assym.inc",
            "elf-vdso.so.o",
            "elf-vdso32.so.o",
            "force-dynamic-hack.c",
        ],
        build,
        env=env,
    )
    run(["sh", source / "sys/conf/newvers.sh", "GENERIC"], build, env=env)
    fragment = build / "struct-explorer-capture.mk"
    fragment.write_text(
        ".PHONY: struct-explorer-force\nstruct-explorer-force:\n"
        "${CFILES:T:R:S/$/.o/}: struct-explorer-force\n"
    )
    cfiles = re.search(r"^CFILES=(.*)$", text, re.M)[1].split()
    objects = [Path(name).with_suffix(".o").name for name in cfiles]
    result = subprocess.run(
        [
            str(a)
            for a in [*make, "-f", "Makefile", "-f", fragment, "-nk", "-j1", *objects]
        ],
        cwd=build,
        env=env,
        capture_output=True,
        text=True,
    )
    log = build / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"GENERIC command capture failed; see {log}")
    commands = parse_log(result.stdout, build)
    expected = {
        (build / f.replace("$S", str(source / "sys"))).resolve()
        for f in re.search(r"^CFILES=(.*)$", text, re.M)[1].split()
    }
    if not expected.issubset({Path(c["file"]) for c in commands}):
        raise ValueError("Captured commands omit configured GENERIC C files")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} FreeBSD compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
