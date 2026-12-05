"""Recover native Make commands from completed object targets, preserving VPATH."""

import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

from .capture_make import parse_log


def completed_commands(build, make_arguments=None):
    groups = defaultdict(set)
    for file in build.rglob("*"):
        if file.suffix not in (".o", ".opic", ".lo") or file.stem.startswith(
            ("conftest", "confdefs")
        ):
            continue
        directory = file.parent
        while directory != build.parent and not (directory / "Makefile").is_file():
            directory = directory.parent
        if directory == build.parent:
            continue
        relative = file.relative_to(directory)
        if ".libs" in relative.parts or file.suffix == ".o":
            libtool = directory / (file.stem + ".lo")
            if libtool.exists():
                relative = libtool.relative_to(directory)
        elif relative.parts[0] == "pic" and (directory / file.name).exists():
            relative = Path(file.name)
        # Python's extension builder owns these; Make has no object rule.
        if "build/temp." in relative.as_posix():
            continue
        groups[directory].add(relative.as_posix())
    commands = []
    for directory, targets in sorted(groups.items()):
        # Forcing source basenames with -W can override VPATH and invent a
        # nonexistent input. Force the actual object prerequisite instead.
        with tempfile.NamedTemporaryFile(mode="w", suffix=".mk") as force:
            force.write(
                ".PHONY: struct-explorer-force\nstruct-explorer-force:\n"
                + "\n".join(t + ": struct-explorer-force" for t in sorted(targets))
                + "\n"
            )
            force.flush()
            result = subprocess.run(
                [
                    "make",
                    "-nkw",
                    "-j1",
                    "-o",
                    "Makefile",
                    "-f",
                    "Makefile",
                    "-f",
                    force.name,
                    *(make_arguments(directory) if make_arguments else []),
                    *sorted(targets),
                ],
                cwd=directory,
                capture_output=True,
                text=True,
            )
        if result.returncode:
            raise RuntimeError(f"Make capture failed in {directory}: {result.stderr}")
        try:
            captured = parse_log(result.stdout, directory)
        except ValueError as error:
            if str(error) != "No compiler commands found in Make output":
                raise
            captured = []
        missing = [c["file"] for c in captured if not Path(c["file"]).is_file()]
        if missing:
            raise ValueError(f"Captured missing sources: {missing[:4]}")
        commands.extend(captured)
    if not commands:
        raise ValueError(f"No completed C/C++ objects in {build}")
    return commands
