"""Capture AFL++'s native build, including LLVM/GCC instrumentation, for analysis."""

import argparse
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    build.mkdir(parents=True, exist_ok=True)
    # Prefer the system LLVM installation over unrelated copies in /usr/local.
    llvm = Path("/usr/bin/llvm-config")
    if not llvm.is_file():
        llvm = Path(shutil.which("llvm-config") or "llvm-config")

    def llvm_value(option):
        return subprocess.check_output([str(llvm), option], text=True).strip()

    include = Path(llvm_value("--includedir"))
    isolated = build / "system-llvm"
    isolated.mkdir(exist_ok=True)
    for name in ("llvm", "llvm-c"):
        link = isolated / name
        target = include / name
        if link.is_symlink() and link.resolve() != target.resolve():
            link.unlink()
        if not link.exists():
            link.symlink_to(target, target_is_directory=True)
    gcc = subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip()
    major, minor, *_ = map(int, gcc.split("."))
    flags = {
        option: shlex.join(shlex.split(llvm_value(option)))
        for option in ("--cxxflags", "--ldflags")
    }
    result = subprocess.run(
        ["make", "-nkw", "-j1", "-o", "test_build", "all", f"LLVM_CONFIG={llvm}"],
        cwd=source,
        capture_output=True,
        text=True,
    )
    (build / "commands.log").write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(
            f"Build command capture failed; see {build / 'commands.log'}"
        )
    directory = source
    commands = []
    for line in result.stdout.splitlines():
        entered = re.search(r"Entering directory ['`](.+)'", line)
        if entered:
            directory = Path(entered[1])
            continue
        if "Leaving directory" in line:
            directory = source
            continue
        if not re.match(r"^(?:\S*/)?(?:cc|gcc|g\+\+|clang|clang\+\+) ", line):
            continue
        for option, value in flags.items():
            line = line.replace(f"$({llvm} {option})", value)
        if "$(" in line or "`" in line:
            raise ValueError(f"Unresolved compiler arguments: {line}")
        args = shlex.split(line.split(" 2>/dev/null", 1)[0])
        if "-m32" in args:
            continue  # This profile targets the native x86_64 build.
        files = [
            arg
            for arg in args[1:]
            if arg.endswith((".c", ".cc", ".cpp")) and (directory / arg).is_file()
        ]
        for file in files:
            path = (directory / file).resolve()
            if not path.is_relative_to(source):
                continue
            relative = path.relative_to(source).as_posix()
            if not relative.startswith(
                ("src/", "instrumentation/", "utils/aflpp_driver/")
            ):
                continue
            argv = [arg for arg in args if arg not in files or arg == file]
            argv.insert(1, f"-I{isolated}")
            if relative.startswith("instrumentation/afl-gcc-"):
                # GCC's plugin headers select APIs using the host GCC version;
                # Clang's __GNUC__ compatibility value would select older APIs.
                argv.insert(1, f"-DGCC_VERSION={major * 1000 + minor}")
            command = {
                "directory": str(directory),
                "file": str(path),
                "arguments": argv,
            }
            if command not in commands:
                commands.append(command)
    if not any("afl-llvm-common.cc" in c["file"] for c in commands):
        raise ValueError("The captured build is missing LLVM instrumentation")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    (build / "compilers.json").write_text(
        json.dumps({"llvm": llvm_value("--version"), "gcc": gcc}, indent=2) + "\n"
    )
    print(f"Prepared {len(commands)} native AFL++ commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
