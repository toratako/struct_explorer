"""Prepare both halves of Proton's OpenVR bridge using Wine's makedep."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from capture_make import parse_log


def run(args, cwd, env=None):
    subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=True)


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    wine = source / "wine"
    if not (wine / "configure.ac").is_file():
        run(
            [
                "git",
                "-c",
                "submodule.wine.url=https://github.com/ValveSoftware/wine.git",
                "submodule",
                "update",
                "--init",
                "--depth",
                "1",
                "wine",
            ],
            source,
        )
    env = {**os.environ, "XDG_CACHE_HOME": str(build / "host-cache")}
    if not (wine / "configure").is_file():
        run(["./autogen.sh"], wine, env)
    run(["./configure", "--enable-win64"], wine, env)
    wine_makefile = (wine / "Makefile").read_text()
    headers = sorted(set(re.findall(r"^(include/[^\s:]+\.h):$", wine_makefile, re.M)))
    run(["make", "-j2", *headers], wine, env)
    include = source / "analysis-include"
    include.mkdir(exist_ok=True)
    vulkan = Path(
        subprocess.check_output(
            ["pkg-config", "--variable=includedir", "vulkan"], text=True
        ).strip()
    )
    for name in ("vulkan", "vk_video"):
        if not (include / name).exists():
            (include / name).symlink_to(vulkan / name, target_is_directory=True)
    # Follow make/rules-makedep.mk: reuse Wine's compiler configuration while
    # replacing SUBDIRS with this external module. No Wine DLLs are linked.
    text = re.split(r"^all:\s*$", wine_makefile, maxsplit=1, flags=re.M)[0] + "all:\n"
    text, count = re.subn(
        r"^SUBDIRS\s*=.*?(?=\n[^\t ])",
        lambda _: "SUBDIRS = " + str(source / "vrclient_x64"),
        text,
        flags=re.M | re.S,
    )
    if count != 1:
        raise ValueError("Wine's module list was not found")
    settings = {
        "srcdir": str(wine),
        "objdir": str(wine),
        "toolsdir": str(wine),
        "TOP_INSTALL_LIB": "dlls/src-vrclient",
        "PE_ARCHS": "x86_64",
        "CFLAGS": f"-I{include}",
        "CPPFLAGS": f"-I{include}",
        "CXXFLAGS": f"-std=c++17 -I{include}",
        "x86_64_CFLAGS": f"-I{include}",
        "x86_64_CPPFLAGS": f"-I{include}",
        "x86_64_CXXFLAGS": f"-std=c++17 -I{include}",
    }
    for name, value in settings.items():
        pattern = r"^" + re.escape(name) + r"\s*=.*$"
        if re.search(pattern, text, re.M):
            text = re.sub(pattern, lambda _: name + " = " + value, text, flags=re.M)
        else:
            text = name + " = " + value + "\n" + text
    (build / "Makefile").write_text(text)
    (build / "config.status").touch()
    run([wine / "tools/makedep"], build, env)
    text = (build / "Makefile").read_text()
    objects = sorted(set(re.findall(r"^([^\s:]+\.o):", text, re.M)))
    module = (source / "vrclient_x64/Makefile.in").read_text()
    sources = (
        re.search(r"^SOURCES = (.*)", module, re.M | re.S)[1]
        .replace("\\\n", " ")
        .split()
    )
    sources = [
        source / "vrclient_x64" / p for p in sources if Path(p).suffix in (".c", ".cpp")
    ]
    # Pretend source timestamps changed, so already built objects remain listed.
    result = subprocess.run(
        [
            "make",
            "-nkw",
            "-j1",
            *(a for p in sources for a in ("-W", str(p))),
            *objects,
        ],
        cwd=build,
        env=env,
        capture_output=True,
        text=True,
    )
    log = build / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"Bridge command capture failed; see {log}")
    commands = parse_log(result.stdout, build)
    if {str(p) for p in sources} != {c["file"] for c in commands}:
        raise ValueError("Captured bridge sources differ from Makefile.in")
    for command in commands:
        if command["file"].endswith("/vrsystem_manual.c"):
            # This source calls calloc/free without including their declarations.
            command["arguments"].extend(("-include", "stdlib.h"))
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} Proton compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
