"""Prepare the default Linux OBS frontend, plugins and scripting sources."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path


def run(args, cwd=None):
    subprocess.run([str(a) for a in args], cwd=cwd, check=True)


def checkout(cache, name, repository, revision):
    directory = (cache / name).resolve()
    if not (directory / ".git").exists():
        directory.mkdir(parents=True, exist_ok=True)
        run(["git", "init", "-q"], directory)
        run(
            [
                "git",
                "fetch",
                "--depth",
                "1",
                f"https://github.com/{repository}.git",
                revision,
            ],
            directory,
        )
        run(["git", "checkout", "--detach", revision], directory)
    actual = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=directory, text=True
    ).strip()
    if actual != revision:
        raise ValueError(f"{name} requires commit {revision}")
    return directory


def prepare(source, build, cache):
    source, build, cache = source.resolve(), build.resolve(), cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    for module in ("plugins/obs-browser", "plugins/obs-websocket"):
        if not (source / module / "CMakeLists.txt").is_file():
            run(
                ["git", "submodule", "update", "--init", "--depth", "1", module], source
            )
    nvcodec = checkout(
        cache,
        "nv-codec-headers",
        "FFmpeg/nv-codec-headers",
        "e844e5b26f46bb77479f063029595293aa8f812d",
    )
    websocket = checkout(
        cache,
        "websocketpp",
        "zaphoyd/websocketpp",
        "56123c87598f8b1dd471be83ca841ceae07f95ba",
    )
    asio = checkout(
        cache, "asio", "chriskohlhoff/asio", "03ae834edbace31a96157b89bf50e5ee464e5ef9"
    )
    mbedtls = checkout(
        cache, "mbedtls", "Mbed-TLS/mbedtls", "8c89224991adff88d53cd380f42a2baa36f91454"
    )
    mbed_build = (cache / "mbedtls-build").resolve()
    mbed_install = (cache / "mbedtls-install").resolve()
    # MbedTLS's generator needs jsonschema and jinja2; use an installed Python
    # with those build dependencies without changing the indexer's interpreter.
    python = next(
        (
            p
            for p in dict.fromkeys((sys.executable, "/usr/bin/python3"))
            if subprocess.run(
                [p, "-c", "import jsonschema, jinja2"], capture_output=True
            ).returncode
            == 0
        ),
        None,
    )
    if python is None:
        raise ValueError("MbedTLS preparation requires Python jsonschema and jinja2")
    run(
        [
            "cmake",
            "-S",
            mbedtls,
            "-B",
            mbed_build,
            "-G",
            "Ninja",
            "-DENABLE_TESTING=OFF",
            "-DENABLE_PROGRAMS=OFF",
            "-DCMAKE_BUILD_TYPE=RelWithDebInfo",
            f"-DCMAKE_INSTALL_PREFIX={mbed_install}",
            f"-DPython3_EXECUTABLE={python}",
        ]
    )
    run(["cmake", "--build", mbed_build, "-j2"])
    run(["cmake", "--install", mbed_build])
    aja = (cache / "aja").resolve()
    aja.mkdir(parents=True, exist_ok=True)
    archive = aja / "sdk.zip"
    if not archive.exists():
        urllib.request.urlretrieve(
            "https://github.com/aja-video/libajantv2/releases/download/ntv2_17_1_3/ntv2sdklinux_ubuntu_17.1.3.1408-8d6359b19.zip",
            archive,
        )
    if (
        hashlib.sha256(archive.read_bytes()).hexdigest()
        != "9ff12e7cf4538307525c66acac573d24eb0d4803f18b81928a0d29386e14da06"
    ):
        raise ValueError("AJA archive checksum mismatch")
    destination = aja / "release"
    with zipfile.ZipFile(archive) as package:
        for entry in package.infolist():
            if not entry.is_dir() and any(
                part in ("includes", "lib") for part in Path(entry.filename).parts
            ):
                package.extract(entry, destination)
    sdk = destination / "ntv2sdklinux_ubuntu_17.1.3.1408-8d6359b19"
    run(
        [
            "cmake",
            "-S",
            source,
            "-B",
            build,
            "-G",
            "Ninja",
            "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
            "-DCMAKE_BUILD_TYPE=RelWithDebInfo",
            "-DOBS_VERSION_OVERRIDE=33.0.3",
            "-DENABLE_FRONTEND=ON",
            "-DENABLE_SCRIPTING=ON",
            f"-D_LIBAJANTV2_NEW_INCLUDE_DIR={sdk}/includes",
            f"-DLibAJANTV2_LIBRARY_RELEASE={sdk}/lib/libajantv2.a",
            f"-DFFnvcodec_INCLUDE_DIR={nvcodec}/include",
            f"-DWebsocketpp_INCLUDE_DIR={websocket}",
            f"-DAsio_INCLUDE_DIR={asio}/asio/include",
            f"-DMbedTLS_DIR={mbed_install}/cmake",
        ]
    )
    # Run generators directly: Qt's autogen target also depends on linked plugin
    # libraries, which are unnecessary for their declaration/translation-unit inputs.
    for info in sorted(build.glob("**/AutogenInfo.json")):
        run(["cmake", "-E", "cmake_autogen", info, "RelWithDebInfo"], build)
    for info in sorted(build.glob("**/AutoRcc*.json")):
        run(["cmake", "-E", "cmake_autorcc", info, "RelWithDebInfo"], build)
    database = build / "compile_commands.json"
    commands = json.loads(database.read_text())
    for file in sorted(
        {Path(c["file"]) for c in commands if not Path(c["file"]).is_file()}
    ):
        if not file.is_relative_to(build):
            raise ValueError(f"Missing source file: {file}")
        target = file.relative_to(build).as_posix()
        command = subprocess.check_output(
            ["ninja", "-C", str(build), "-t", "commands", target], text=True
        ).splitlines()[-1]
        subprocess.run(command, cwd=build, shell=True, check=True)
    print(f"Prepared {len(commands)} OBS compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        / "struct-explorer/obs",
    )
    args = parser.parse_args()
    prepare(args.source, args.build, args.cache)


if __name__ == "__main__":
    main()
