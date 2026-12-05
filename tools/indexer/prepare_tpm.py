"""Generate TPM's compilation database with compatible OpenSSL headers."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

# The reference implementation checks OpenSSL's private bignum layout and
# rejects >= 3.6. Keep the dependency and its configuration reproducible.
OPENSSL_REVISION = "ff36838bb69801cad56823159a036977bcbe5c75"
OPENSSL_SHA256 = "0419330d8f30ca9437474cf7ae239661698d7796f9522ab2912c9e4ed01e0150"


def run(args, cwd):
    subprocess.run([str(arg) for arg in args], cwd=cwd, check=True)


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    dependency = build / f"openssl-{OPENSSL_REVISION}"
    archive = build / "openssl-source.tar.gz"
    if not dependency.is_dir():
        if not archive.is_file():
            urllib.request.urlretrieve(
                f"https://codeload.github.com/quictls/openssl/tar.gz/{OPENSSL_REVISION}",
                archive,
            )
        if hashlib.sha256(archive.read_bytes()).hexdigest() != OPENSSL_SHA256:
            raise ValueError("OpenSSL source archive checksum mismatch")
        with tarfile.open(archive) as compressed:
            compressed.extractall(build, filter="data")
    generated = build / "openssl-build"
    generated.mkdir(exist_ok=True)
    run([dependency / "Configure", "linux-x86_64"], generated)
    run(["make", "build_generated"], generated)
    include = build / "openssl/include"
    destination = include / "openssl"
    destination.mkdir(parents=True, exist_ok=True)
    for directory in (dependency / "include/openssl", generated / "include/openssl"):
        for header in directory.glob("*.h"):
            shutil.copyfile(header, destination / header.name)
    run(
        [
            "cmake",
            "-S",
            source / "TPMCmd",
            "-B",
            build,
            "-G",
            "Ninja",
            "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
            f"-DOPENSSL_INCLUDE_DIR={include}",
        ],
        build,
    )
    database = build / "compile_commands.json"
    commands = json.loads(database.read_text())
    # The upstream crypto adapter targets omit OpenSSL's include directory.
    # Apply the same pinned headers to them and to the TPM core.
    import shlex

    for command in commands:
        args = command.get("arguments") or shlex.split(command.pop("command"))
        command["arguments"] = [args[0], f"-I{include}", *args[1:]]
    database.write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} TPM compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
