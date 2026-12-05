"""Capture OP-TEE's Arm64 build and stage exported TA headers without linking TAs."""

import argparse
import json
import shlex
import subprocess
from pathlib import Path

from capture_make import parse_log


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    build.mkdir(parents=True, exist_ok=True)
    output = build.relative_to(source) if build.is_relative_to(source) else build
    settings = [
        f"O={output}",
        "PLATFORM=vexpress-qemu_armv8a",
        "CFG_ARM64_core=y",
        "COMPILER=clang",
    ]
    subprocess.run(
        ["make", *settings, str(output / "include/generated/conf.h")],
        cwd=source,
        check=True,
    )
    result = subprocess.run(
        ["make", "-nkw", "-j1", *settings], cwd=source, capture_output=True, text=True
    )
    (build / "compile_commands.make.log").write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(
            "OP-TEE command capture failed; see compile_commands.make.log"
        )
    commands = parse_log(result.stdout, source)
    # Use the export list emitted by OP-TEE itself. Links retain the original
    # declaration locations when the same API is included from core and TAs.
    for line in result.stdout.splitlines():
        if "cp -P " not in line or "export-ta_" not in line:
            continue
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";")
        lexer.whitespace_split = True
        tokens = list(lexer)
        if "cp" not in tokens:
            continue
        copy = tokens[tokens.index("cp") :]
        if len(copy) != 4 or copy[1] != "-P":
            raise ValueError(f"Unexpected TA header export: {line}")
        original, destination = (source / copy[2]).resolve(), source / copy[3]
        if destination.suffix != ".h" or not original.is_file():
            continue
        if not destination.parent.resolve().is_relative_to(build):
            raise ValueError(f"TA header export escapes build: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() or destination.is_symlink():
            if destination.resolve() == original:
                continue
            if destination.read_bytes() != original.read_bytes():
                raise ValueError(f"Different existing exported header: {destination}")
            destination.unlink()
        destination.symlink_to(original)
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
