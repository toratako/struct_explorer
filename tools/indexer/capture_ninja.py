"""Select compilation commands required by configured Ninja targets."""

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path


def select_commands(commands, inputs):
    selected = []
    for command in commands:
        output = command.get("output")
        if not output:
            args = command.get("arguments") or shlex.split(command["command"])
            if "-o" in args and args.index("-o") + 1 < len(args):
                output = args[args.index("-o") + 1]
        if not output:
            raise ValueError(f"Compilation command has no output: {command['file']}")
        if (Path(command["directory"]) / output).resolve() in inputs:
            selected.append(command)
    if not selected:
        raise ValueError("No compilation commands are required by the selected targets")
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--build", type=Path, required=True, help="Ninja build directory"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="selected compilation database"
    )
    parser.add_argument(
        "--target", action="append", help="Ninja target; repeatable (default: all)"
    )
    args = parser.parse_args()
    try:
        build = args.build.resolve(strict=True)
        native = build / "compile_commands.json"
        if args.output.resolve() == native:
            raise ValueError("Output must differ from Ninja's compile_commands.json")
        lines = subprocess.check_output(
            ["ninja", "-C", str(build), "-t", "inputs", *(args.target or ["all"])],
            text=True,
        ).splitlines()
        inputs = {(build / path).resolve() for path in lines}
        commands = json.loads(native.read_text())
        selected = select_commands(commands, inputs)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(".tmp")
        temporary.write_text(json.dumps(selected, indent=2) + "\n")
        temporary.replace(args.output)
        print(
            json.dumps(
                {
                    "selected": len(selected),
                    "total": len(commands),
                    "output": str(args.output),
                }
            )
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"capture_ninja: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
