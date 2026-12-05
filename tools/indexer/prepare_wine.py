"""Prepare Wine's native/PE source inputs and standalone legacy SDK headers."""

import argparse
import json
import re
import shlex
import subprocess
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    if source != build:
        raise ValueError("This Wine profile uses its in-tree configured Makefile")
    subprocess.run(["./configure", "--enable-win64"], cwd=source, check=True)
    text = (source / "Makefile").read_text()
    headers = sorted(set(re.findall(r"^([^\s:]+\.(?:h|inc)):", text, re.M)))
    headers = [p for p in headers if "$" not in p and "/tests/" not in p]
    subprocess.run(["make", "-j2", *headers], cwd=source, check=True)
    objects = sorted(
        set(re.findall(r"^([^\s:]+\.o):[^\n]*\.(?:c|cc|cpp|cxx)(?=\s|$)", text, re.M))
    )
    objects = [
        p
        for p in objects
        if "/tests/" not in p and not p.startswith("programs/winetest/")
    ]
    fragment = source / "struct-explorer-capture.mk"
    fragment.write_text(
        ".PHONY: struct-explorer-force\nstruct-explorer-force:\n"
        + " ".join(objects)
        + ": struct-explorer-force\n"
    )
    # makedep is itself in the object list. Do not remake the configured
    # Makefile through that forced prerequisite and restart Make indefinitely.
    make = [
        "make",
        "-o",
        "Makefile",
        "-f",
        "Makefile",
        "-f",
        str(fragment),
        "-nkw",
        "-j1",
        *objects,
    ]
    result = subprocess.run(make, cwd=source, capture_output=True, text=True)
    log = source / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"Wine object command capture failed; see {log}")
    commands = parse_log(result.stdout, source)
    for file in sorted(
        {Path(c["file"]) for c in commands if not Path(c["file"]).is_file()}
    ):
        if not file.is_relative_to(source):
            raise ValueError(f"Missing external source: {file}")
        subprocess.run(
            ["make", "-j2", file.relative_to(source).as_posix()], cwd=source, check=True
        )
    # These unused SDK headers need independent contexts: dvdif duplicates the
    # newer strmif declarations, and GetMessage is also a WinUser macro.
    directory = source / "analysis-include"
    directory.mkdir(exist_ok=True)
    wrappers = {
        "bdaiface_enums.c": '#include "windows.h"\n#include "oleauto.h"\n#include "bdatypes.h"\n#include "bdaiface_enums.h"\n',
        "dvdif.c": '#include "windows.h"\ntypedef struct IGraphBuilder IGraphBuilder;\n#include "dvdif.h"\n',
        "dxgidebug.c": '#include "windows.h"\n#undef GetMessage\n#include "dxgidebug.h"\n',
    }
    context = next(c for c in commands if c["file"].endswith("/dlls/acledit/main.c"))
    for name, contents in wrappers.items():
        file = directory / name
        file.write_text(contents)
        args = context.get("arguments") or shlex.split(context["command"])
        args = [
            str(file)
            if not a.startswith("-")
            and (Path(context["directory"]) / a).resolve() == Path(context["file"])
            else a
            for a in args
        ]
        if "-o" in args:
            args[args.index("-o") + 1] = str(file.with_suffix(".o"))
        commands.append(
            {"directory": context["directory"], "file": str(file), "arguments": args}
        )
    (source / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} Wine compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
