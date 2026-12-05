"""Capture glibc compiler commands from prepared object targets without -B.

The configured default build must have completed first. Forcing only source
prerequisites avoids repeatedly rebuilding configure and host bootstrap tools.
"""

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.indexer.capture_make import parse_log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    build = source / "build"
    base = source / ".struct-explorer"
    (base / "logs").mkdir(parents=True, exist_ok=True)
    groups = defaultdict(lambda: {"targets": set(), "inputs": set()})
    for dep in sorted(build.rglob("*.d")):
        text = (
            dep.read_text(errors="replace")
            .replace("\\\n", " ")
            .replace("$(common-objpfx)", str(build) + "/")
        )
        if ":" not in text:
            continue
        target, body = text.split(":", 1)
        parts = body.split()
        if not parts or not parts[0].endswith((".c", ".cc", ".cpp")):
            continue
        folder = dep.relative_to(build).parts[0]
        if folder == "support" or not (source / folder / "Makefile").is_file():
            continue
        rtld = Path(target.strip()).name.startswith("rtld-")
        g = groups[(folder, rtld)]
        g["targets"].add(target.strip())
        g["inputs"].add(parts[0])
    commands = []
    for (folder, rtld), g in sorted(groups.items()):
        options = []
        for f in sorted(g["inputs"]):
            options.extend(["-W", f])
        if rtld:
            options += [
                "-f",
                "Makefile",
                "-f",
                "../elf/rtld-Rules",
                "rtld-modules=" + " ".join(Path(t).name for t in sorted(g["targets"])),
            ]
        r = subprocess.run(
            [
                "make",
                "-nkw",
                "-j1",
                "subdir=" + folder,
                "..=../",
                "objdir=" + str(build),
                *options,
                *sorted(g["targets"]),
            ],
            cwd=source / folder,
            capture_output=True,
            text=True,
        )
        log = base / "logs" / f"glibc-capture-{folder}-{rtld}.log"
        log.write_text(r.stdout + r.stderr)
        if r.returncode:
            raise RuntimeError(str(log))
        try:
            cs = parse_log(r.stdout, source / folder)
        except ValueError as e:
            if str(e) == "No compiler commands found in Make output":
                cs = []
            else:
                raise
        commands.extend(cs)
        print(folder, rtld, len(cs), len(g["targets"]), flush=True)

    # GCC's x86-64 comparison-result mode is signed DI (verified with GCC
    # sizeof/alignment assertions); Clang does not recognize its GCC alias.
    soft_context = None
    for command in commands:
        if Path(command["file"]).name == "e_sqrtf128.c":
            command["arguments"].append("-D__libgcc_cmp_return__=__DI__")
            soft_context = command
    if soft_context is None:
        raise ValueError("The x86-64 soft-fp compiler context is missing")
    wrapper = base / "soft-fp-headers.c"
    wrapper.write_text(
        "\n".join(
            f'#include "soft-fp/{name}.h"'
            for name in (
                "soft-fp",
                "single",
                "double",
                "quad",
                "extended",
                "half",
                "brain",
            )
        )
        + "\n"
    )
    commands.append(
        {
            "directory": soft_context["directory"],
            "file": str(wrapper),
            "arguments": [
                str(wrapper)
                if not arg.startswith("-")
                and (Path(soft_context["directory"]) / arg).resolve()
                == Path(soft_context["file"])
                else arg
                for arg in soft_context["arguments"]
            ],
        }
    )
    brain = source / "soft-fp/brain.h"
    text = brain.read_text()
    old = "typedef float BFtype __attribute__ ((mode (BF)));"
    if text.count(old) != 1:
        raise ValueError("Unexpected glibc BF mode declaration")
    # GCC confirms that mode(BF) and __bf16 have identical size/alignment.
    (base / "brain.h").write_text(text.replace(old, "typedef __bf16 BFtype;"))
    digits = source / "locale/indigitswc.h"
    text = digits.read_text()
    old = "wcdigits[n] = _NL_CURRENT (LC_CTYPE, _NL_CTYPE_INDIGITS0_WC + n);"
    if text.count(old) != 1:
        raise ValueError("Unexpected glibc wide-digit accessor")
    (base / "indigitswc.h").write_text(
        text.replace(
            old,
            "wcdigits[n] = (const wchar_t *) _NL_CURRENT (LC_CTYPE, _NL_CTYPE_INDIGITS0_WC + n);",
        )
    )
    mappings = [
        (brain, base / "brain.h"),
        (digits, base / "indigitswc.h"),
    ]
    vfs = base / "vfs-headers.json"
    vfs.write_text(
        json.dumps(
            {
                "version": 0,
                "use-external-names": False,
                "roots": [
                    {"type": "file", "name": str(a), "external-contents": str(b)}
                    for a, b in mappings
                ],
            },
            indent=2,
        )
        + "\n"
    )
    commands[-1]["arguments"].extend(("-ivfsoverlay", str(vfs)))
    context = next(c for c in commands if Path(c["file"]).name == "printf_fp.c")
    for name, contents in (
        (
            "locale-headers",
            '#include "locale/localeinfo.h"\n#include "locale/indigitswc.h"\n',
        ),
        (
            "i18n-char",
            '#include "locale/localeinfo.h"\n#include <string.h>\n#define CHAR_T char\n#include "stdio-common/_i18n_number.h"\n',
        ),
        (
            "i18n-wide",
            '#include "locale/localeinfo.h"\n#include <string.h>\n#define CHAR_T wchar_t\n#define COMPILE_WPRINTF 1\n#include "stdio-common/_i18n_number.h"\n',
        ),
    ):
        file = base / (name + ".c")
        file.write_text(contents)
        argv = [
            str(file)
            if not arg.startswith("-")
            and (Path(context["directory"]) / arg).resolve() == Path(context["file"])
            else arg
            for arg in context["arguments"]
        ]
        commands.append(
            {
                "directory": context["directory"],
                "file": str(file),
                "arguments": [*argv, "-ivfsoverlay", str(vfs)],
            }
        )
    print("total", len(commands))
    output = build / "compile_commands.json"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(commands, indent=2) + "\n")
    temporary.replace(output)


if __name__ == "__main__":
    main()
