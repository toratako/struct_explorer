"""Prepare matching LLVM headers and Mesa's Clang parsing contexts."""

import argparse
import json
import shlex
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--llvm-headers", action="store_true")
    args = parser.parse_args()
    build = args.build.resolve()
    if args.llvm_headers:
        include = Path(
            subprocess.check_output(
                ["/usr/bin/llvm-config", "--includedir"], text=True
            ).strip()
        )
        isolated = build / "system-llvm"
        isolated.mkdir(parents=True, exist_ok=True)
        for name in ("llvm", "llvm-c", "clang", "clang-c"):
            target = include / name
            if not target.is_dir():
                raise ValueError(f"LLVM header directory is missing: {target}")
            link = isolated / name
            if link.is_symlink() and link.resolve() != target.resolve():
                link.unlink()
            if not link.exists():
                link.symlink_to(target, target_is_directory=True)
            elif link.resolve() != target.resolve():
                raise ValueError(f"LLVM header path is not the selected SDK: {link}")
        # The profile passes this nonstandard path explicitly, ahead of any
        # unrelated LLVM headers under /usr/local/include.
        return
    commands = json.loads((build / "compile_commands.selected.json").read_text())
    for command in commands:
        if Path(command["file"]).name == "nir_constant_expressions.c":
            argv = command.get("arguments") or shlex.split(command["command"])
            # GCC's _p builtins are unavailable in Clang. These feature flags
            # select only integer helper bodies in util/u_overflow.h; Mesa's
            # existing fallback preserves functionality and all record types.
            command["arguments"] = [
                *argv,
                "-UHAVE___BUILTIN_ADD_OVERFLOW_P",
                "-UHAVE___BUILTIN_SUB_OVERFLOW_P",
            ]
            command.pop("command", None)
    # NAK's C interface is consumed directly by Rust bindgen, so no ordinary
    # C translation unit carries its complete Nouveau winsys include context.
    generated = subprocess.check_output(
        [
            "ninja",
            "-C",
            str(build),
            "-t",
            "commands",
            "src/nouveau/compiler/nak_bindings.rs",
        ],
        text=True,
    )
    bindgen = next(
        argv
        for line in generated.splitlines()
        if (argv := shlex.split(line))
        and Path(argv[0]).name == "bindgen"
        and "nak_bindings.h" in argv[1]
    )
    header = (build / bindgen[1]).resolve()
    commands.append(
        {
            "directory": str(build),
            "file": str(header),
            "arguments": [
                "cc",
                *bindgen[bindgen.index("--") + 1 :],
                "-x",
                "c",
                "-c",
                str(header),
            ],
        }
    )
    output = build / "compile_commands.indexer.json"
    output.write_text(json.dumps(commands, indent=2) + "\n")


if __name__ == "__main__":
    main()
