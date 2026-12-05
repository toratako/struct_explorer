"""Prepare native GCC declarations and the configured language frontends."""

import argparse
import json
import subprocess
from pathlib import Path

from capture_make import parse_log


def run(args, cwd):
    subprocess.run([str(a) for a in args], cwd=cwd, check=True)


def capture(directory, objects_expression, source):
    fragment = directory / "struct-explorer-capture.mk"
    fragment.write_text(
        f"struct_explorer_objects = {objects_expression}\n"
        ".PHONY: struct-explorer-list struct-explorer-force\n"
        "struct-explorer-list:\n\t$(file >struct-explorer-objects.txt,$(struct_explorer_objects))\n\t@:\n"
        "struct-explorer-force:\n$(struct_explorer_objects): struct-explorer-force\n"
    )
    make = ["make", "-C", str(directory), "-f", "Makefile", "-f", str(fragment)]
    run([*make, "struct-explorer-list"], source)
    objects = sorted(
        set((directory / "struct-explorer-objects.txt").read_text().split())
    )
    result = subprocess.run(
        [*make, "-nkw", "-j1", *objects], capture_output=True, text=True
    )
    log = directory / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"GCC object command capture failed; see {log}")
    return parse_log(result.stdout, directory)


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    run([source / "configure", "--disable-bootstrap", "--disable-multilib"], build)
    run(
        [
            "make",
            "-j2",
            "configure-gcc",
            "configure-libcpp",
            "all-build-libiberty",
            "all-build-libcpp",
            "all-libcpp",
            "all-libdecnumber",
            "all-libbacktrace",
            "all-libcody",
        ],
        build,
    )
    gcc = build / "gcc"
    fragment = gcc / "struct-explorer-inputs.mk"
    module_version = (
        " s-cp-module-version" if (source / "gcc/DEV-PHASE").read_text().strip() else ""
    )
    fragment.write_text(
        "include Makefile\n.PHONY: struct-explorer-inputs\n"
        "struct-explorer-inputs: $(generated_files) "
        "$(patsubst %.o,%.cc,$(filter insn-%.o,$(ALL_HOST_OBJS))) "
        "insn-constants.h insn-config.h insn-codes.h insn-attr.h insn-flags.h "
        "insn-attr-common.h options.cc options-save.cc options-urls.cc "
        f"gcc-nm.cc gcc-ranlib.cc i386-builtin-types.inc{module_version}\n"
    )
    run(["make", "-C", gcc, "-f", fragment, "-j2", "struct-explorer-inputs"], source)
    # Compiler checksums depend on linked compiler executables and contain only
    # byte arrays. Capture all other configured objects, plus the native tools.
    commands = capture(
        gcc, "$(filter-out %-checksum.o,$(ALL_HOST_OBJS)) $(wildcard build/*.o)", source
    )
    commands += capture(build / "libcpp", "$(libcpp_a_SOURCES:.cc=.o)", source)
    if any(not Path(c["file"]).is_file() for c in commands):
        raise ValueError("GCC command capture contains missing generated sources")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} GCC compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
