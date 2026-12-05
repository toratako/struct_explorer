"""Capture libseccomp library and tool objects without linking the library."""

import argparse
import json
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
    commands = []
    for name in ("src", "tools"):
        directory = source / name
        # Recursive Make cannot see the unbuilt library from its sibling
        # directory. Only its tools' link targets need that prerequisite.
        options = ["-o", "../src/libseccomp.la"] if name == "tools" else []
        for file in sorted(directory.glob("*.c")):
            options.extend(("-W", file.name))
        result = subprocess.run(
            ["make", "-nkw", "-j1", *options, "all"],
            cwd=directory,
            capture_output=True,
            text=True,
        )
        log = source / f"compile_commands.{name}.log"
        log.write_text(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(f"Make capture failed; see {log}")
        commands.extend(parse_log(result.stdout, directory))
    (source / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")


if __name__ == "__main__":
    main()
