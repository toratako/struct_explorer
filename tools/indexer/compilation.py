"""Read compiler invocations without executing commands from the build database."""

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CompileCommand:
    file: Path
    directory: Path
    arguments: tuple[str, ...]
    compiler: str
    contents: str | None = None
    include_after: tuple[str, ...] = ()


OUTPUT_OPTIONS = {"-o", "-MF", "-MT", "-MQ", "-MJ", "--output", "--dependency-file"}


def response_arguments(arguments, directory, active=()):
    result = []
    for arg in arguments:
        if not arg.startswith("@"):
            result.append(arg)
            continue
        if arg in ("@OUTPUT@", "@DEPFILE@") and result and result[-1] in OUTPUT_OPTIONS:
            # Meson custom compile entries retain these output placeholders.
            # They are discarded below, not compiler response-file inputs.
            result.append(arg)
            continue
        path = (directory / arg[1:]).resolve()
        if path in active:
            raise ValueError(f"Recursive compiler response file: {path}")
        result.extend(
            response_arguments(
                shlex.split(path.read_text()), directory, (*active, path)
            )
        )
    return result


def parser_arguments(arguments, directory, source):
    expanded = []
    for arg in arguments:
        if not arg.startswith("-Wp,"):
            expanded.append(arg)
            continue
        forwarded = iter(arg[4:].split(","))
        for option in forwarded:
            if option in ("-MD", "-MMD", "-MF", "-MT", "-MQ"):
                next(forwarded, None)
            else:
                expanded.append(option)
    args = expanded
    while args and Path(args[0]).name in ("ccache", "sccache", "distcc", "icecc"):
        args.pop(0)
    if not args or args[0].startswith("-"):
        raise ValueError("Compile command must start with a compiler executable")
    compiler = args.pop(0)
    result = [f"-working-directory={directory}", "-fparse-all-comments"]
    if (
        re.search(r"(?:g\+\+|clang\+\+|c\+\+)(?:-\d+)?$", Path(compiler).name)
        and source.suffix in (".c", ".h", ".i")
        and not any(a.startswith("-x") for a in args)
    ):
        result.extend(("-x", "c++"))
    target = re.match(
        r"(.+)-(?:gcc|g\+\+|clang|clang\+\+)(?:-\d+)?$", Path(compiler).name
    )
    if target and not any(a.startswith(("--target", "-target")) for a in args):
        result.append("--target=" + target.group(1))
    value_options = {
        "-I",
        "-isystem",
        "-iquote",
        "-idirafter",
        "-include",
        "-imacros",
        "-isysroot",
        "--sysroot",
        "-resource-dir",
        "-target",
        "--target",
        "-x",
        "-D",
        "-U",
        "-gcc-toolchain",
        "--gcc-toolchain",
    }
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg in OUTPUT_OPTIONS or arg in ("--param", "-mllvm"):
            if i == len(args):
                raise ValueError(f"Missing value after {arg}")
            i += 1
            continue
        if arg in value_options:
            if i == len(args):
                raise ValueError(f"Missing value after {arg}")
            result.extend((arg, args[i]))
            i += 1
            continue
        if arg in ("-c", "-S", "-E", "-M", "-MM", "-MD", "-MMD", "-MP", "-MG", "--"):
            continue
        if arg.startswith(
            ("-o", "-MF", "-MT", "-MQ", "-MJ", "--output=", "--dependency-file=")
        ):
            continue
        # Diagnostics and dependency/code-generation flags do not define types.
        if arg.startswith(
            ("-W", "-fdiagnostics-", "-fmessage-length=", "--param=")
        ) or (arg.startswith("-g") and not arg.startswith("-gcc-toolchain=")):
            continue
        if arg in (
            "-pedantic-errors",
            "-fno-var-tracking",
            "-fno-allow-store-data-races",
            "-fconserve-stack",
            "-fno-tree-sra",
            "-fno-tree-ch",
            "-fno-tree-switch-conversion",
            "-fira-hoist-pressure",
            "-fno-guess-branch-probability",
            "-fno-fp-int-builtin-inexact",
            "-fno-tree-loop-distribute-patterns",
            "-fno-toplevel-reorder",
            "-malign-data=abi",
            "-mno-direct-extern-access",
            "-mmanual-endbr",
            "-mrecord-mcount",
            "-mabi=ms",
            "-mindirect-branch-register",
            "-maccumulate-outgoing-args",
            "-fno-var-tracking-assignments",
            "-fno-link-libatomic",
            "-fpch-deps",
            "-fmodule-local-hints",
            "-fno-module-local-hints",
        ):
            continue
        if arg.startswith(
            (
                "-fzero-init-padding-bits=",
                "-fvect-cost-model=",
                "-fira-region=",
                "-fstack-check=",
                "-flifetime-dse=",
                "-freorder-blocks-algorithm=",
                "-fmin-function-alignment=",
                "-finline-stringops=",
                "-mpreferred-stack-boundary=",
                "-mincoming-stack-boundary=",
                "-mindirect-branch=",
                "-mfunction-return=",
                "-mmemcpy-strategy=",
                "-mmemset-strategy=",
            )
        ):
            continue
        # Chromium's constructor debug-info placement does not affect AST
        # declarations. Keep rejecting arbitrary frontend/plugin options.
        if arg == "-Xclang" and i < len(args) and args[i] == "-fuse-ctor-homing":
            i += 1
            continue
        if arg.startswith(("-fplugin", "-load", "-plugin")) or arg in (
            "-Xclang",
            "-Xpreprocessor",
        ):
            raise ValueError(f"Unsupported compiler extension argument: {arg}")
        if not arg.startswith("-") and (directory / arg).resolve() == source:
            continue
        result.append(arg)
    return compiler, tuple(result)


def read_commands(path, source, overrides=(), resource_dir=None):
    data = json.loads(path.read_text())
    if not isinstance(data, list) or not data:
        raise ValueError("Compilation database must be a nonempty JSON array")
    commands = []
    excluded = []
    outside = []
    seen = set()
    for index, entry in enumerate(data):
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(k), str) and entry[k].strip()
            for k in ("directory", "file")
        ):
            raise ValueError(f"Invalid compilation database entry {index}")
        directory = (path.parent / entry["directory"]).resolve()
        file = (directory / entry["file"]).resolve()
        argv = entry.get("arguments")
        if argv is None and isinstance(entry.get("command"), str):
            argv = shlex.split(entry["command"])
        if (
            not isinstance(argv, list)
            or not argv
            or not all(isinstance(a, str) and a for a in argv)
        ):
            raise ValueError(f"Invalid compiler arguments in entry {index}")
        argv = response_arguments(argv, directory)
        relative = (
            file.relative_to(source).as_posix()
            if file.is_relative_to(source)
            else "@build/" + file.relative_to(path.parent).as_posix()
            if file.is_relative_to(path.parent)
            else str(file)
        )
        if "-E" in argv or "/E" in argv or "/EP" in argv:
            excluded.append(
                {"file": relative, "reason": "preprocessing-only build step"}
            )
            continue
        if file.suffix not in (
            ".c",
            ".cc",
            ".cpp",
            ".cxx",
            ".c++",
            ".C",
            ".m",
            ".mm",
            ".i",
            ".ii",
            ".h",
            ".hpp",
            ".hh",
        ):
            excluded.append(
                {"file": relative, "reason": "not a C/C++/Objective-C translation unit"}
            )
            continue
        if not file.is_relative_to(source) and not file.is_relative_to(path.parent):
            excluded.append({"file": str(file), "reason": "outside source directory"})
            outside.append(str(file))
            continue
        compiler, args = parser_arguments(argv, directory, file)
        args = (*args, *overrides)
        if resource_dir and not any(
            a.lstrip("-").startswith("resource-dir") for a in args
        ):
            args = (*args, "-resource-dir", str(resource_dir))
        key = (file, args)
        if key not in seen:
            commands.append(CompileCommand(file, directory, args, compiler))
            seen.add(key)
    if not commands:
        raise ValueError("Compilation database has no source-local C/C++ commands")
    return commands, excluded, outside
