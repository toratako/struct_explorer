"""Build and capture the configured VirtualBox Linux kernel modules locally."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.capture_make import parse_log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--kernel",
        type=Path,
        default=Path("/lib/modules") / platform.release() / "build",
    )
    args = parser.parse_args()
    source, kernel = args.source.resolve(), args.kernel.absolute()
    binary = source / "out/linux.amd64/release/bin"
    modules = [
        ("vboxdrv", binary / "src/vboxdrv", None),
        (
            "vboxnetadp",
            binary / "src/vboxnetadp",
            binary / "src/vboxdrv/Module.symvers",
        ),
        (
            "vboxnetflt",
            binary / "src/vboxnetflt",
            binary / "src/vboxdrv/Module.symvers",
        ),
        ("vboxguest", binary / "additions/src/vboxguest", None),
        (
            "vboxsf",
            binary / "additions/src/vboxsf",
            binary / "additions/src/vboxguest/Module.symvers",
        ),
    ]
    commands = []
    for name, directory, symbols in modules:
        argv = ["make", "-C", str(directory), "-j3", "V=1", "KERN_DIR=" + str(kernel)]
        if symbols:
            argv.append("KBUILD_EXTRA_SYMBOLS=" + str(symbols))
        subprocess.run(argv, check=True)
        # The .mod list is authoritative. Ignore stale objects from earlier
        # configurations, and retain upstream's default combined source groups.
        objects = (directory / (name + ".mod")).read_text().split()
        objects.append(name + ".mod.o")
        for relative in objects:
            obj = directory / relative
            saved = obj.with_name("." + obj.name + ".cmd")
            line = next(
                line.split(":=", 1)[1]
                for line in saved.read_text().splitlines()
                if line.startswith("savedcmd_")
            )
            try:
                commands.extend(parse_log(line, directory))
            except ValueError as error:
                if str(error) != "No compiler commands found in Make output":
                    raise
    (source / "compile_commands.kernel.json").write_text(
        json.dumps(commands, indent=2) + "\n"
    )
    metadata = source / ".struct-explorer/kernel.json"
    metadata.parent.mkdir(exist_ok=True)
    metadata.write_text(
        json.dumps(
            {
                "headers": str(kernel.resolve()),
                "release": (kernel / "include/generated/utsrelease.h")
                .read_text()
                .strip(),
                "configuration_sha256": hashlib.sha256(
                    (kernel / "include/generated/autoconf.h").read_bytes()
                ).hexdigest(),
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
