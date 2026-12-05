"""Capture perl compiler commands from prepared object targets without -B.

The configured default build must have completed first. Forcing only source
prerequisites avoids repeatedly rebuilding configure and host bootstrap tools.
"""

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.capture_make import parse_log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    base = source / ".struct-explorer"
    (base / "logs").mkdir(parents=True, exist_ok=True)
    commands = []
    for directory in sorted({p.parent for p in source.rglob("*.o")}):
        if not any((directory / n).is_file() for n in ["makefile", "Makefile"]):
            continue
        objects = sorted(p.name for p in directory.glob("*.o"))
        options = []
        for p in sorted(directory.glob("*.c")):
            options.extend(["-W", p.name])
        r = subprocess.run(
            [
                "make",
                "-nkw",
                "-j1",
                "-o",
                "Makefile",
                "-o",
                "makefile",
                *options,
                *objects,
            ],
            cwd=directory,
            capture_output=True,
            text=True,
        )
        log = (
            base
            / "logs"
            / (
                "perl-capture-"
                + str(directory.relative_to(source)).replace("/", "_")
                + ".log"
            )
        )
        log.write_text(r.stdout + r.stderr)
        if r.returncode:
            raise RuntimeError(str(log))

        def flags(m):
            argv = shlex.split(m[1])
            if argv[:2] != ["sh", "cflags"]:
                raise ValueError("Unexpected Perl cflags command")
            return subprocess.check_output(argv, cwd=directory, text=True).strip()

        text = re.sub(r"`(sh\s+cflags\s+[^`]+)`", flags, r.stdout)
        try:
            cs = parse_log(text, directory)
        except ValueError as e:
            if str(e) == "No compiler commands found in Make output":
                cs = []
            else:
                raise
        commands.extend(cs)
        print(directory.relative_to(source), len(cs), flush=True)

    print("total", len(commands))
    output = source / "compile_commands.json"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(commands, indent=2) + "\n")
    temporary.replace(output)


if __name__ == "__main__":
    main()
