"""Prepare the x86_64 KVM application context and read Unikraft's compiler scripts."""

import argparse
import json
import shlex
import subprocess
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    build.mkdir(parents=True, exist_ok=True)
    app = source / ".struct-explorer-app"
    app.mkdir(exist_ok=True)
    for name, contents in {
        "Config.uk": "",
        "Makefile.uk": "$(eval $(call addlib,appstruct))\nAPPSTRUCT_SRCS-y += $(APPSTRUCT_BASE)/main.c\n",
        "main.c": "int main(void) { return 0; }\n",
    }.items():
        path = app / name
        if path.exists() and path.read_text() != contents:
            raise ValueError(f"Existing application input differs: {path}")
        path.write_text(contents)
    if not (app / ".config").exists():
        seed = (build / "struct-explorer.config").read_text()
        (app / ".config").write_text(seed.replace("{source}", str(source)))
    command = ["make", "-C", str(source), f"A={app}", f"O={build}"]
    subprocess.run([*command, "olddefconfig"], check=True)
    subprocess.run([*command, "prepare"], check=True)
    generated = [
        build / "libuklibid/include/uk/bits/libid.h",
        build / "libuklibid/namemap.c",
        build / "libuklibid/selfids.c",
    ]
    subprocess.run([*command, *map(str, generated)], check=True)
    result = subprocess.run(
        [*command, "-nkw", "-j1", "all"], capture_output=True, text=True
    )
    (build / "compile_commands.make.log").write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(
            "Unikraft command capture failed; see compile_commands.make.log"
        )
    scripts = set()
    for line in result.stdout.splitlines():
        tokens = shlex.split(line)
        for index, token in enumerate(tokens[:-1]):
            if token == "/bin/sh" and tokens[index + 1].endswith(".o.cmd"):
                path = Path(tokens[index + 1]).resolve()
                if not path.is_relative_to(build):
                    raise ValueError(f"Compiler script escapes build: {path}")
                scripts.add(path)
    commands = []
    for path in sorted(scripts):
        try:
            commands.extend(parse_log(path.read_text(), build))
        except ValueError as error:
            if str(error) != "No compiler commands found in Make output":
                raise
    if not commands:
        raise ValueError("No C compilation commands found")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
