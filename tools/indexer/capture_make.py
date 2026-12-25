"""Capture Make compiler commands without evaluating shell text from its output."""

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

COMPILER = re.compile(r"(?:.+-)?(?:cc|gcc|g\+\+|clang|clang\+\+|c\+\+)(?:-\d+)?$")
AUTOMAKE_SOURCE = re.compile(
    r"`test -f (?:'([^']+)'|([A-Za-z0-9_./+-]+)) \|\| echo "
    r"(?:'([^']*)'|([A-Za-z0-9_./+-]+))`([^\s;]+)"
)
SOURCE_BRANCH = re.compile(
    r"if \[ -r ([A-Za-z0-9_./+-]+) \]; then\s*(.*?);\s*else\s*(.*?);\s*fi"
)


class NoCompilerCommands(ValueError):
    """The log is readable but invokes no compiler."""


def parse_log(text, source):
    directory = source
    stack = []
    commands = []
    for line in text.replace("\\\n", " ").splitlines():
        entered = re.search(r"make(?:\[\d+\])?: Entering directory ['`](.+)'", line)
        if entered:
            stack.append(directory)
            directory = Path(entered[1])
            continue
        if re.search(r"make(?:\[\d+\])?: Leaving directory", line):
            directory = stack.pop() if stack else source
            continue

        def automake(match):
            file = match[1] if match[1] is not None else match[2]
            prefix = match[3] if match[3] is not None else match[4]
            path = match[5] if (directory / file).is_file() else prefix + match[5]
            return shlex.quote(path)

        line = AUTOMAKE_SOURCE.sub(automake, line)
        line = SOURCE_BRANCH.sub(
            lambda m: m[2] if (directory / m[1]).is_file() else m[3], line
        )
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:
            continue  # Make diagnostics need not be valid shell syntax.
        segments = [[]]
        for token in tokens:
            if token in (";", "&&", "||", "|", "&"):
                segments.append([])
            else:
                segments[-1].append(token)
        for segment in segments:
            index = next(
                (
                    i
                    for i, token in enumerate(segment)
                    if COMPILER.fullmatch(Path(token).name)
                ),
                None,
            )
            if index is None or (segment and segment[0] in ("echo", "printf")):
                continue
            # Libtool accepts these options after the compiler name. They
            # select an object variant and are not compiler arguments.
            args = [
                arg
                for arg in segment[index:]
                if arg not in ("-prefer-pic", "-prefer-non-pic")
            ]
            if "-E" in args:
                continue
            for i, token in enumerate(args):
                if token in (">", ">>", "<", "2>"):
                    args = args[: i - (i > 0 and args[i - 1].isdigit())]
                    break
            files = []
            previous = None
            for arg in args[1:]:
                if previous not in ("-o", "-MF", "-MT", "-MQ") and not arg.startswith(
                    "-"
                ):
                    if Path(arg).suffix in (".c", ".cc", ".cpp", ".cxx", ".C"):
                        files.append(arg)
                previous = arg
            if not files:
                continue
            if any("`" in arg or "$(" in arg for arg in args):
                raise ValueError(
                    "Compiler command contains unresolved shell substitution"
                )
            for file in files:
                command = {
                    "directory": str(directory),
                    "file": str((directory / file).resolve()),
                    "arguments": [
                        arg for arg in args if arg not in files or arg == file
                    ],
                }
                if command not in commands:
                    commands.append(command)
    if not commands:
        raise NoCompilerCommands("No compiler commands found in Make output")
    return commands


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--source", type=Path, required=True, help="Make working directory"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="compilation database to write"
    )
    parser.add_argument(
        "--log", type=Path, help="read an existing Make log instead of running Make"
    )
    parser.add_argument(
        "make_args", nargs=argparse.REMAINDER, help="Make targets/options after --"
    )
    args = parser.parse_args()
    if args.log and args.make_args:
        parser.error("--log cannot be combined with Make arguments")
    try:
        source = args.source.resolve(strict=True)
        if args.log:
            text = args.log.read_text()
        else:
            make_args = (
                args.make_args[1:] if args.make_args[:1] == ["--"] else args.make_args
            )
            result = subprocess.run(
                ["make", "-nkw", "-j1", *make_args],
                cwd=source,
                capture_output=True,
                text=True,
            )
            log = args.output.with_suffix(".make.log")
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(result.stdout + result.stderr)
            if result.returncode:
                raise ValueError(f"Make exited {result.returncode}; see {log}")
            text = result.stdout
        commands = parse_log(text, source)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(".tmp")
        temporary.write_text(json.dumps(commands, indent=2) + "\n")
        temporary.replace(args.output)
        print(json.dumps({"commands": len(commands), "output": str(args.output)}))
    except (OSError, ValueError) as error:
        print(f"capture_make: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
