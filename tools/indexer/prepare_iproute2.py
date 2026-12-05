"""Capture iproute2's Make commands and resolve its fixed pkg-config query."""

import argparse
import json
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
    result = subprocess.run(
        [
            "make",
            "-nkw",
            "-j1",
            "MAKE=make -o ../lib/libutil.a -o ../lib/libnetlink.a",
            "V=1",
            "all",
        ],
        cwd=source,
        capture_output=True,
        text=True,
    )
    log = source / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"Make capture failed; see {log}")
    text = result.stdout
    for option in ("--cflags", "--libs"):
        expression = f"$(pkg-config xtables {option})"
        if expression in text:
            flags = subprocess.check_output(
                ["pkg-config", "xtables", option], text=True
            )
            text = text.replace(expression, shlex.join(shlex.split(flags)))
    commands = parse_log(text, source)
    (source / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    missing = {Path(c["file"]) for c in commands if not Path(c["file"]).is_file()}
    for directory in sorted({p.parent for p in missing}):
        subprocess.run(
            ["make", *[p.name for p in sorted(missing) if p.parent == directory]],
            cwd=directory,
            check=True,
        )
    # The root Makefile exports these Yacc flags to tc. Invoking its sub-make
    # directly without them creates the C parser but omits the lexer header.
    subprocess.run(
        [
            "make",
            "-C",
            str(source / "tc"),
            "YACCFLAGS=-d -t -v",
            "-W",
            "emp_ematch.y",
            "emp_ematch.tab.c",
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
