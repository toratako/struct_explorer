"""Generate native VirtualBox inputs and record configured object recipes."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.capture_make import parse_log
from tools.indexer.selection import matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("profile", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    profile = json.loads(args.profile.read_text())
    directory = source / ".struct-explorer"
    directory.mkdir(exist_ok=True)
    exported = subprocess.check_output(
        [
            "bash",
            "-c",
            'source "$1"; env -0',
            "prepare-virtualbox",
            str(source / "env.sh"),
        ],
        cwd=source,
    )
    environment = dict(
        item.decode().split("=", 1) for item in exported.split(b"\0") if b"=" in item
    )
    # Keep caller-supplied native generators (for example yasm) available.
    environment["PATH"] += os.pathsep + os.environ["PATH"]
    kmk = [str(source / "kBuild/kBuild/bin/linux.amd64/kmk")]
    javac = shutil.which("javac", path=environment["PATH"])
    if javac:
        java_home = Path(
            environment.get("JAVA_HOME") or Path(javac).resolve().parents[1]
        )
        version = subprocess.check_output(
            [str(java_home / "bin/javac"), "-version"],
            text=True,
            stderr=subprocess.STDOUT,
        ).split()[1]
        numbers = [int(part) for part in re.findall(r"\d+", version)[:3]]
        numbers += [0] * (3 - len(numbers))
        kmk += [
            "VBOX_JAVA_HOME=" + str(java_home),
            "VBOX_JAVA_VERSION="
            + str(numbers[0] * 10000 + numbers[1] * 100 + numbers[2]),
        ]
    qmake = shutil.which("qmake6", path=environment["PATH"])
    if qmake:
        libexec = subprocess.check_output(
            [qmake, "-query", "QT_INSTALL_LIBEXECS"], text=True, env=environment
        ).strip()
        kmk.append("PATH_TOOL_QT6_LIBEXEC=" + libexec)
        headers = (
            os.environ.get("STRUCT_EXPLORER_QT_INCLUDE")
            or subprocess.check_output(
                [qmake, "-query", "QT_INSTALL_HEADERS"], text=True, env=environment
            ).strip()
        )
        # configure can retain the QtCore pkg-config subdirectory as the SDK
        # root; kBuild appends QtWidgets/QtCore itself and needs the parent.
        kmk.append("PATH_SDK_QT6_INC=" + headers)

    def run(arguments, **kwargs):
        return subprocess.run([*kmk, *arguments], cwd=source, env=environment, **kwargs)

    def owned(file):
        if not file.is_relative_to(source):
            return False
        name = file.relative_to(source).as_posix()
        return matches(name, profile["source_globs"]) and not matches(
            name, profile["exclude_globs"]
        )

    run(
        ["-j3", "pass_bldprogs", "testidlhdr", "testapiwrappers", "testschemadefs"],
        check=True,
    )
    run(
        [
            "-j3",
            "vboxdrv-src",
            "VBoxNetAdp-src",
            "VBoxNetFlt-src",
            "vboxguest-src",
            "vboxsf-src",
        ],
        check=True,
    )
    result = run(["-qp"], capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr)
    graph = {}
    for line in result.stdout.replace("\\\n", " ").splitlines():
        if not line.startswith(str(source / "out")) or ": " not in line:
            continue
        target, dependencies = line.split(": ", 1)
        if "=" in dependencies:
            continue  # Target-specific variable assignment, not prerequisites.
        for name in target.split():
            if name.startswith(str(source / "out")):
                graph.setdefault(name, set()).update(
                    item
                    for item in dependencies.split()
                    if item.startswith(str(source) + "/")
                )
    suffixes = {".c", ".cc", ".cpp", ".cxx", ".C"}
    objects = sorted(
        target
        for target, dependencies in graph.items()
        if target.endswith(".o")
        and owned(Path(target))
        and any(
            Path(file).suffix in suffixes and owned(Path(file)) for file in dependencies
        )
    )
    if not objects:
        raise ValueError("No configured VirtualBox C/C++ objects found")
    log = directory / "objects.make.log"
    with log.open("w") as output:
        for start in range(0, len(objects), 300):
            # Object targets avoid unrelated final-library link prerequisites.
            # -B preserves recipes for objects already built by generators.
            run(
                ["-nB", "KBUILD_VERBOSE=2", *objects[start : start + 300]],
                stdout=output,
                stderr=subprocess.STDOUT,
                check=True,
            )
    commands = [c for c in parse_log(log.read_text(), source) if owned(Path(c["file"]))]
    include_roots = set()
    for command in commands:
        argv = command["arguments"]
        for index, argument in enumerate(argv):
            name = (
                argv[index + 1]
                if argument == "-I"
                else argument[2:]
                if argument.startswith("-I")
                else None
            )
            if name:
                path = (Path(command["directory"]) / name).resolve()
                if path.is_relative_to(source / "out"):
                    include_roots.add(path)
    generated = {c["file"] for c in commands if not Path(c["file"]).is_file()}
    generated.update(
        name
        for name in graph
        if Path(name).suffix in (".h", ".hpp", ".inc", ".hex", ".moc")
        and not any(part.startswith(("tst", "test")) for part in Path(name).parts)
        and any(Path(name).is_relative_to(root) for root in include_roots)
    )
    generated = sorted(generated)
    for start in range(0, len(generated), 200):
        run(["-j3", *generated[start : start + 200]], check=True)
    missing = [c["file"] for c in commands if not Path(c["file"]).is_file()]
    if missing:
        raise ValueError(f"Missing configured VirtualBox sources: {missing[:5]}")
    output = source / "compile_commands.json"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(commands, indent=2) + "\n")
    temporary.replace(output)


if __name__ == "__main__":
    main()
