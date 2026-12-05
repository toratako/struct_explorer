"""Prepare Gramine's pinned, patched dependency headers for LibOS analysis."""

import argparse
import subprocess
from pathlib import Path


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    toml = "tomlc99-208203af46bdbdb29ba199660ed78d09c220b6c5"
    required = {
        "uthash-2.1.0": "src/uthash.h",
        toml: "toml.h",
        "mbedtls-3.6.3": "mbedtls-3.6.3/include/mbedtls/ssl.h",
    }
    missing = [
        name
        for name, header in required.items()
        if not (source / "subprojects" / name / header).is_file()
    ]
    if missing:
        subprocess.run(
            ["meson", "subprojects", "download", *missing], cwd=source, check=True
        )
    for name, directory in (
        ("uthash", source / "subprojects/uthash-2.1.0/src"),
        ("toml", source / "subprojects" / toml),
    ):
        destination = build / "deps" / name
        destination.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "patch",
                "-p1",
                "--quiet",
                "--directory",
                str(directory),
                "--input",
                str(directory / (name + ".h.patch")),
                "--output",
                str(destination / (name + ".h")),
            ],
            check=True,
        )
    commit = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "--verify", "HEAD"], text=True
    ).strip()
    header = source / "libos/include/gramine_hash.h.in"
    destination = build / "include"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "gramine_hash.h").write_text(
        header.read_text().replace("@GRAMINE_COMMIT_HASH_MARKER@", commit)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
