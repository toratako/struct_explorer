"""Capture host libbpf and its public BPF headers in their own target contexts."""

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
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    source, build = args.source.resolve(), args.build.resolve()
    options = []
    for file in sorted((source / "src").glob("*.c")):
        options.extend(("-W", file.name))
    result = subprocess.run(
        ["make", "-nkw", "-j1", *options, "all", "V=1"],
        cwd=source / "src",
        capture_output=True,
        text=True,
    )
    log = build / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(f"Make capture failed; see {log}")
    commands = parse_log(result.stdout, source / "src")
    host_wrapper = build / "host-headers.c"
    host_wrapper.write_text("#include <linux/types.h>\n#include <linux/list.h>\n")
    host = commands[0]
    commands.append(
        {
            "directory": host["directory"],
            "file": str(host_wrapper),
            "arguments": [
                str(host_wrapper)
                if not arg.startswith("-")
                and (Path(host["directory"]) / arg).resolve() == Path(host["file"])
                else arg
                for arg in host["arguments"]
            ],
        }
    )
    # These installed headers are for BPF programs, not for the host library.
    # Use Linux UAPI types and x86 register definitions, avoiding libbpf's
    # private host-only linux/types.h compatibility header.
    wrapper = build / "bpf-headers.c"
    wrapper.write_text(
        "#include <stdbool.h>\n"
        "#include <linux/types.h>\n"
        "#include <asm/ptrace.h>\n"
        "#include <linux/bpf.h>\n"
        '#include "bpf_helpers.h"\n'
        '#include "bpf_core_read.h"\n'
        '#include "bpf_endian.h"\n'
        '#include "bpf_tracing.h"\n'
        '#include "usdt.bpf.h"\n'
    )
    commands.append(
        {
            "directory": str(build),
            "file": str(wrapper),
            "arguments": [
                "clang",
                "--target=bpfel",
                "-D__TARGET_ARCH_x86",
                "-I" + str(source / "src"),
                "-I" + str(source / "include/uapi"),
                "-c",
                str(wrapper),
            ],
        }
    )
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")


if __name__ == "__main__":
    main()
