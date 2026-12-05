"""Prepare WSL's Linux build inputs using its pinned SDK and source lists."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tarfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


def download(url, path, checksum=None):
    if not path.exists():
        urllib.request.urlretrieve(url, path)
    if checksum and hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        raise ValueError(f"Checksum mismatch: {path.name}")


def dependencies(source, cache):
    cache.mkdir(parents=True, exist_ok=True)
    packages = {
        p.get("id").lower(): p.get("version")
        for p in ET.parse(source / "packages.config").getroot()
    }
    feed = ET.parse(source / "nuget.config").find(".//packageSources/add").get("value")
    endpoint = None
    locations = []
    for name in ("microsoft.wsl.linuxsdk", "microsoft.wsl.dependencies.amd64fre"):
        version = packages[name]
        filename = f"{name}.{version}.nupkg"
        archive = cache / filename
        if not archive.exists():
            if endpoint is None:
                index = json.load(urllib.request.urlopen(feed))
                endpoint = next(
                    r["@id"]
                    for r in index["resources"]
                    if r["@type"].startswith("PackageBaseAddress")
                )
            download(f"{endpoint}{name}/{version}/{filename}", archive)
        destination = cache / f"{name}-{version}"
        if not (destination / ".complete").exists():
            with zipfile.ZipFile(archive) as compressed:
                compressed.extractall(destination)
            (destination / ".complete").touch()
        locations.append(destination)
    archive = cache / "gsl-v4.0.0.tar.gz"
    download(
        "https://codeload.github.com/microsoft/GSL/tar.gz/refs/tags/v4.0.0",
        archive,
        "f0e32cb10654fea91ad56bde89170d78cfbf4363ee0b01d8f097de2ba49f6ce9",
    )
    if not (cache / "GSL-4.0.0/include/gsl/gsl").is_file():
        with tarfile.open(archive) as compressed:
            compressed.extractall(cache, filter="data")
    archive = cache / "json-v3.12.0.tar.xz"
    download(
        "https://github.com/nlohmann/json/releases/download/v3.12.0/json.tar.xz",
        archive,
        "42f6e95cad6ec532fd372391373363b62a14af6d771056dbfc86160e6dfff7aa",
    )
    if not (cache / "json/include/nlohmann/json.hpp").is_file():
        with tarfile.open(archive) as compressed:
            compressed.extractall(cache, filter="data")
    return (*locations, cache / "GSL-4.0.0/include", cache / "json/include")


def localization(source, destination):
    # Reuse the upstream generator's C++ templates on hosts without PowerShell.
    # Keep all languages, message signatures and fallback order intact.
    script = (source / "tools/generateLocalizationHeader.ps1").read_text()
    prologue, epilogue = re.findall(r'\$content \+?= @"\n(.*?)\n"@', script, re.S)
    templates = re.findall(r"return '(.*?)' -f", script, re.S)
    strings = {}
    for path in sorted((source / "localization/strings").glob("*/Resources.resw")):
        entries = {}
        for entry in ET.parse(path).getroot().findall("data"):
            name = entry.get("name")
            if name in entries:
                raise ValueError(f"Duplicate resource: {name}")
            if not name.startswith("Settings_"):
                entries[name] = entry.findtext("value") or ""
        strings[path.parent.name] = entries
    blocks = [prologue]
    for name, value in strings["en-US"].items():
        locales = ["en-US", *(k for k in strings if k != "en-US")]
        rows = [
            '{TEXT("' + locale + '"), TEXT(R"(' + strings[locale][name] + ')")}'
            for locale in locales
            if name in strings[locale]
        ]
        table = (
            "static const std::vector<std::pair<TString, const TChar*>> strings {"
            + ",\n".join(rows)
            + "}"
        )
        count = value.replace("{{", "").count("{")
        if not count:
            blocks.append(templates[0].format(name, value.split("\n")[0], table))
        else:
            numbers = range(1, count + 1)
            blocks.append(
                templates[1].format(
                    name,
                    ", ".join(f"typename T{i}" for i in numbers),
                    ", ".join(f"const T{i}& arg{i}" for i in numbers),
                    ", ".join(f"arg{i}" for i in numbers),
                    value.split("\n")[0],
                    table,
                )
            )
    blocks.append(epilogue)
    destination.write_text("\n".join(blocks))


def prepare(source, build, cache):
    source, build, cache = source.resolve(), build.resolve(), cache.resolve()
    sdk, deps, gsl, json_include = dependencies(source, cache)
    sdk = sdk / "x86_64"
    deps = deps / "build/native"
    generated = build / "generated"
    generated.mkdir(parents=True, exist_ok=True)
    localization(source, generated / "Localization.h")
    resource = subprocess.check_output(
        ["clang", "-print-resource-dir"], text=True
    ).strip()
    common = [
        "clang",
        "--target=x86_64-unknown-linux-musl",
        "-nostdinc",
        "-isystem",
        str(sdk / "include"),
        "-isystem",
        str(Path(resource) / "include"),
        "-isystem",
        str(gsl),
        "-isystem",
        str(deps / "include/lxcore"),
        "-isystem",
        str(deps / "include/schemas"),
        "-I" + str(json_include),
        "-I" + str(generated),
        "-D_POSIX_C_SOURCE=200809L",
        "-Dswprintf_s=swprintf",
        "-fms-extensions",
        "-D_GNU_SOURCE=1",
        "-D_LARGEFILE64_SOURCE",
        "-D_AMD64_",
        '-DWSL_PACKAGE_VERSION="3.0.5"',
        "-DWSL_PACKAGE_VERSION_MAJOR=3",
        "-DWSL_PACKAGE_VERSION_MINOR=0",
        "-DWSL_PACKAGE_VERSION_REVISION=5",
        "-DNDEBUG",
    ]
    for directory in (
        "src/linux/inc",
        "src/linux/mountutil",
        "src/linux/plan9",
        "src/shared/configfile",
        "src/shared/inc",
        "src/linux/init",
        "src/linux/netlinkutil",
    ):
        common.append("-I" + str(source / directory))
    commands = []
    for directory in (
        "src/linux/init",
        "src/linux/netlinkutil",
        "src/linux/mountutil",
        "src/linux/plan9",
        "src/shared/configfile",
    ):
        text = (source / directory / "CMakeLists.txt").read_text()
        files = re.search(r"set\(SOURCES\s+(.*?)\)", text, re.S)[1].split()
        for name in files:
            path = (
                source / directory / name.replace("${CMAKE_CURRENT_LIST_DIR}/", "")
            ).resolve()
            if not path.is_file():
                raise ValueError(f"Missing source {path}")
            args = common[:]
            if path.suffix == ".cpp":
                args[1:1] = [
                    "-nostdinc++",
                    "-isystem",
                    str(sdk / "include/c++/v1"),
                    "-std=c++20",
                ]
            else:
                args += ["-std=c99"]
            commands.append(
                {
                    "directory": str(source),
                    "file": str(path),
                    "arguments": [*args, "-c", str(path)],
                }
            )
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    (build / "struct-explorer-settings.json").write_text(
        json.dumps(
            {
                "target": "x86_64-unknown-linux-musl",
                "packageVersion": "3.0.5",
                "sdk": sdk.parent.name,
                "dependencies": deps.parents[1].name,
                "gsl": "4.0.0",
                "json": "3.12.0",
            },
            indent=2,
        )
        + "\n"
    )
    print(f"Prepared {len(commands)} WSL compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        / "struct-explorer/wsl",
    )
    args = parser.parse_args()
    prepare(args.source, args.build, args.cache)


if __name__ == "__main__":
    main()
