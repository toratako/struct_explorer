"""Generate MsQuic's pinned quictls headers without building its libraries."""

import argparse
import shutil
import subprocess
from pathlib import Path


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    dependency = source / "submodules/quictls"
    if not (dependency / "config").is_file():
        subprocess.run(
            [
                "git",
                "-C",
                str(source),
                "submodule",
                "update",
                "--init",
                "--depth",
                "1",
                "submodules/quictls",
            ],
            check=True,
        )
    relative = "_deps/opensslquic-build/submodules/quictls"
    subprocess.run(["ninja", "-C", str(build), relative + "/Makefile"], check=True)
    generated = build / relative
    subprocess.run(["make", "-C", str(generated), "build_generated"], check=True)
    destination = build / "_deps/opensslquic-build/quictls/include/openssl"
    destination.mkdir(parents=True, exist_ok=True)
    for directory in (dependency / "include/openssl", generated / "include/openssl"):
        for header in directory.glob("*.h"):
            shutil.copyfile(header, destination / header.name)
    print(f"Prepared quictls headers in {destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
