"""Generate OVMF X64 DEBUG inputs and capture object compilation commands."""

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from capture_make import parse_log


def run(args, cwd, env):
    subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=True)


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    expected = source / "Build/OvmfX64/DEBUG_GCC"
    if build != expected:
        raise ValueError(f"OvmfPkgX64.dsc uses the build directory {expected}")
    modules = (
        "CryptoPkg/Library/MbedTlsLib/mbedtls",
        "CryptoPkg/Library/OpensslLib/openssl",
        "MdeModulePkg/Library/BrotliCustomDecompressLib/brotli",
        "MdePkg/Library/BaseFdtLib/libfdt",
        "MdePkg/Library/MipiSysTLib/mipisyst",
        "SecurityPkg/DeviceSecurity/SpdmLib/libspdm",
    )
    for module in modules:
        directory = source / module
        if not directory.is_dir() or not any(directory.iterdir()):
            run(
                ["git", "submodule", "update", "--init", "--depth", "1", module],
                source,
                None,
            )
    env = {
        **os.environ,
        "WORKSPACE": str(source),
        "EDK_TOOLS_PATH": str(source / "BaseTools"),
        "PYTHON_COMMAND": sys.executable,
        "PATH": str(source / "BaseTools/BinWrappers/PosixLike")
        + os.pathsep
        + str(source / "BaseTools/Source/C/bin")
        + os.pathsep
        + os.environ["PATH"],
    }
    run(
        [
            "make",
            "-C",
            source / "BaseTools/Source/C",
            "-j2",
            "EXTRA_OPTFLAGS=-Wno-error=unused-but-set-variable",
            "VfrCompile",
            "GenFw",
        ],
        source,
        env,
    )
    run(
        [
            "bash",
            "-c",
            ". ./edksetup.sh >/dev/null && build -p OvmfPkg/OvmfPkgX64.dsc -a X64 -b DEBUG -t GCC -n 2 genmake",
        ],
        source,
        env,
    )
    listings = sorted(build.glob("X64/**/OUTPUT/object_files.lst"))
    if not listings:
        raise ValueError("OVMF did not generate module object lists")
    commands = []
    log_path = build / "compile_commands.make.log"
    with log_path.open("w") as log:
        for listing in listings:
            targets = shlex.split(listing.read_text())
            if not targets:
                continue
            directory = listing.parent.parent
            result = subprocess.run(
                ["make", "-Bnkw", "-j1", *targets],
                cwd=directory,
                env=env,
                capture_output=True,
                text=True,
            )
            log.write(result.stdout + result.stderr)
            if result.returncode:
                raise RuntimeError(f"Module command capture failed; see {log_path}")
            try:
                commands.extend(parse_log(result.stdout, directory))
            except ValueError as error:
                if str(error) != "No compiler commands found in Make output":
                    raise
    for command in commands:
        file = Path(command["file"])
        if not file.is_file():
            if not file.is_relative_to(build):
                raise ValueError(f"Missing source file: {file}")
            run(["make", str(file)], Path(command["directory"]), env)
    resource = subprocess.check_output(
        ["clang", "-print-resource-dir"], text=True
    ).strip()
    for command in commands:
        # Supplemental public headers use both package interfaces. Appending
        # these paths preserves every module's original include precedence.
        command["arguments"].extend(
            (
                "-resource-dir",
                resource,
                "-I" + str(source / "MdeModulePkg/Include"),
                "-I" + str(source / "SecurityPkg/Include"),
            )
        )
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} EDK II compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
