"""Prepare ReactOS amd64 inputs with its CI's Clang 13/GCC 8.4 headers."""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path


def run(args, cwd=None):
    return subprocess.run([str(a) for a in args], cwd=cwd, check=True)


def sdk_header_commands(source, build, commands):
    user = next(c for c in commands if c["file"].endswith("/notepad/main.c"))
    kernel = next(c for c in commands if c["file"].endswith("/ntoskrnl/ps/process.c"))
    cpp = next(
        c
        for c in commands
        if "/dll/win32/shell32/" in c["file"] and c["file"].endswith(".cpp")
    )
    # Unused SDK interfaces need their real user/kernel prerequisites. Old OLE
    # and console declarations must stay separate from their newer counterparts.
    wrappers = {
        "ksproxy.h": (cpp, ["windows.h", "dshow.h", "ks.h", "ksmedia.h"]),
        "objfwd.h": (user, ["windef.h", "basetyps.h"]),
        "ole.h": (user, ["windef.h", "wingdi.h"]),
        "rpcnsip.h": (user, ["windows.h", "rpc.h", "rpcnsi.h"]),
        "usbcamdi.h": (kernel, ["ntddk.h", "usb.h", "usbdlib.h", "strmini.h"]),
        "unknown.h": (kernel, ["ntddk.h"]),
        "usbrpmif.h": (kernel, ["ntddk.h"]),
        "wincontypes.h": (user, ["windef.h"]),
        "ws2bth.h": (user, ["winsock2.h", "windows.h", "bthsdpdef.h"]),
        "wspiapi.h": (user, ["winsock2.h", "windows.h", "ws2tcpip.h"]),
    }
    directory = build / "analysis-include"
    directory.mkdir(exist_ok=True)
    # This unused SDK header has one unmatched final #endif. Correct only that
    # directive through VFS, retaining every declaration and its original path
    # and line number. The source checkout remains untouched.
    original = source / "sdk/include/psdk/usbcamdi.h"
    text = original.read_text()
    ending = "#endif /* !defined(__USB_H) && !defined(__USBDI_H) */\n"
    if not text.endswith(ending):
        raise ValueError("Unexpected USB camera header; review its final directive")
    corrected = directory / "usbcamdi.h"
    corrected.write_text(text[: -len(ending)] + "\n")
    overlay = directory / "vfs.json"
    overlay.write_text(
        json.dumps(
            {
                "version": 0,
                "use-external-names": False,
                "roots": [
                    {
                        "type": "file",
                        "name": str(original),
                        "external-contents": str(corrected),
                    }
                ],
            },
            indent=2,
        )
        + "\n"
    )
    for name, (context, prerequisites) in wrappers.items():
        file = directory / (Path(name).stem + (".cpp" if context is cpp else ".c"))
        file.write_text(
            "".join(f"#include <{header}>\n" for header in prerequisites)
            + f'#include "{source}/sdk/include/psdk/{name}"\n'
        )
        args = [
            str(file)
            if not arg.startswith("-")
            and (Path(context["directory"]) / arg).resolve() == Path(context["file"])
            else arg
            for arg in context["arguments"]
        ]
        if "-o" in args:
            args[args.index("-o") + 1] = str(file.with_suffix(".o"))
        if name == "usbcamdi.h":
            args.extend(("-ivfsoverlay", str(overlay)))
        commands.append(
            {"directory": context["directory"], "file": str(file), "arguments": args}
        )


def prepare(source, build, cache):
    source, build, cache = source.resolve(), build.resolve(), cache.resolve()
    if not shutil.which("clang-13"):
        raise ValueError("ReactOS preparation requires clang-13 on PATH")
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / "RosBE-Unix-2.2.1.tar.bz2"
    if not archive.exists():
        urllib.request.urlretrieve(
            "https://downloads.sourceforge.net/project/reactos/RosBE-Unix/2.2.1/RosBE-Unix-2.2.1.tar.bz2",
            archive,
        )
    if (
        hashlib.sha256(archive.read_bytes()).hexdigest()
        != "d720c0a77dc08c6da3929fd282de3fe7af6d697b6fb104889a0362e770742565"
    ):
        raise ValueError("RosBE archive checksum mismatch")
    rosbe = (cache / "RosBE-Unix-2.2.1").resolve()
    if not rosbe.is_dir():
        with tarfile.open(archive) as package:
            package.extractall(cache, filter="data")
    gcc = (cache / "gcc").resolve()
    if not (gcc / "libstdc++-v3/configure").exists():
        with tarfile.open(rosbe / "sources/gcc.tar.bz2") as package:
            package.extractall(cache, filter="data")
    cxx_build = (cache / "libstdcxx-build").resolve()
    cxx_build.mkdir(parents=True, exist_ok=True)
    run(
        [
            gcc / "libstdc++-v3/configure",
            "--host=x86_64-w64-mingw32",
            "--build=x86_64-pc-linux-gnu",
            f"--prefix={cache}/libstdcxx-install",
            "--enable-fully-dynamic-string",
            "--enable-version-specific-runtime-libs",
            "--disable-shared",
            "--disable-multilib",
            "--disable-nls",
            "--disable-libstdcxx-verbose",
        ],
        cxx_build,
    )
    include = cxx_build / "include"
    cxx_config = include / "x86_64-w64-mingw32/bits/c++config.h"
    # Configure probes the host MinGW runtime. ReactOS's own CRT has no C11
    # quick-exit declarations; these flags only control namespace imports.
    text = re.sub(
        r"^#define (_GLIBCXX_HAVE_(?:AT_)?QUICK_EXIT) .*$",
        "/* ReactOS CRT does not declare quick-exit functions. */",
        cxx_config.read_text(),
        flags=re.M,
    )
    cxx_config.write_text(text)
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
            "-DCMAKE_BUILD_TYPE=Debug",
            f"-DCMAKE_TOOLCHAIN_FILE={source}/toolchain-clang.cmake",
            "-DARCH=amd64",
            "-DPCH=OFF",
            "-DCLANG_VERSION=13",
            "-DDBG=TRUE",
            "-DDLL_EXPORT_VERSION=0x502",
            "-DENABLE_ROSAPPS=OFF",
            "-DENABLE_ROSTESTS=OFF",
            "-DCMAKE_DLLTOOL=" + shutil.which("x86_64-w64-mingw32-dlltool"),
        ]
    )
    run(["ninja", "-C", build, "-j2", "host-tools"])
    rows = subprocess.check_output(
        ["ninja", "-C", str(build), "-t", "targets", "all"], text=True
    ).splitlines()
    headers = sorted(
        {
            line.rsplit(": ", 1)[0]
            for line in rows
            if ": CUSTOM_COMMAND" in line
            and line.rsplit(": ", 1)[0].endswith((".h", ".inc"))
            and not Path(line.rsplit(": ", 1)[0]).is_absolute()
        }
    )
    subprocess.run(["ninja", "-C", str(build), "-k0", "-j2", *headers], check=False)
    database = build / "compile_commands.json"
    commands = json.loads(database.read_text())
    targets = set(headers) | {
        str(Path(c["file"]).relative_to(build))
        for c in commands
        if not Path(c["file"]).exists()
    }
    # A generated input may depend on linked runtime libraries in Ninja's graph.
    # With host tools and prerequisite headers ready, execute its actual generator
    # without building those unrelated runtime binaries.
    for target in sorted(targets):
        if (build / target).exists():
            continue
        command = subprocess.check_output(
            ["ninja", "-C", str(build), "-t", "commands", target], text=True
        ).splitlines()[-1]
        subprocess.run(command, shell=True, cwd=build, check=True)
    resource = subprocess.check_output(
        ["clang-13", "-print-resource-dir"], text=True
    ).strip()
    for entry in commands:
        args = entry.get("arguments") or shlex.split(entry.pop("command"))
        if (
            Path(entry["file"]).suffix in (".cpp", ".cc", ".cxx", ".C")
            and "-nostdinc++" not in args
        ):
            args += [
                "-nostdinc++",
                "-isystem",
                str(include),
                "-isystem",
                str(include / "x86_64-w64-mingw32"),
                "-isystem",
                str(gcc / "libstdc++-v3/libsupc++"),
            ]
        entry["arguments"] = [*args, "-resource-dir", resource]
    sdk_header_commands(source, build, commands)
    database.write_text(json.dumps(commands, indent=2) + "\n")
    (build / "struct-explorer-toolchain.json").write_text(
        json.dumps(
            {
                "clang": "13",
                "cxxHeaders": "GCC 8.4.0 from RosBE-Unix 2.2.1",
                "crtFeatures": {"quick_exit": False, "at_quick_exit": False},
                "architecture": "amd64",
            },
            indent=2,
        )
        + "\n"
    )
    print(f"Prepared {len(commands)} ReactOS compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        / "struct-explorer/reactos",
    )
    args = parser.parse_args()
    prepare(args.source, args.build, args.cache)


if __name__ == "__main__":
    main()
