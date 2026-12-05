"""Supply backend and GNU-asm contexts for unused GStreamer headers."""

import argparse
import json
import shlex
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    source, build = args.source.resolve(), args.build.resolve()
    directory = build / "struct-explorer"
    directory.mkdir(exist_ok=True)
    commands = json.loads((build / "compile_commands.json").read_text())
    for command in commands:
        if Path(command["file"]).name == "gstspanplc.c":
            # SpanDSP 3 exposes the PLC statistics through this documented
            # opt-in; GstSpanPlc reads those real fields for its stats property.
            command["arguments"] = (
                command.get("arguments") or shlex.split(command.pop("command"))
            ) + ["-DSPANDSP_EXPOSE_INTERNAL_STRUCTURES"]
    contexts = [
        (
            "gdk",
            "gstgdkpixbufdec.c",
            "#define GDK_PIXBUF_ENABLE_BACKEND\n"
            '#include "subprojects/gst-plugins-good/ext/gdk_pixbuf/gstgdkanimation.h"\n',
        ),
    ]
    contexts.append(
        (
            "check",
            "gstcheck.c",
            '#include "subprojects/gstreamer/libs/gst/check/check.h"\n',
        )
    )
    mappings = []
    for name, header in (
        ("mmx", "subprojects/gst-plugins-good/gst/deinterlace/tvtime/mmx.h"),
        ("xmmx", "subprojects/gst-plugins-good/gst/goom/xmmx.h"),
    ):
        original = source / header
        text = original.read_text()
        old = ': "eax", "ebx", "ecx", "edx"'
        if text.count(old) != 1:
            raise ValueError(f"Unexpected MMX clobber list in {header}")
        # EAX is already an explicit output (=a); removing its redundant
        # clobber preserves the assembler contract and satisfies Clang.
        overlay = directory / (name + ".h")
        overlay.write_text(text.replace(old, ': "ebx", "ecx", "edx"'))
        mappings.append(
            {"type": "file", "name": str(original), "external-contents": str(overlay)}
        )
        contexts.append(
            (
                name,
                "gstdeinterlace.c" if name == "mmx" else "gstgoom.c",
                f'#include "{header}"\n',
            )
        )
    vfs = directory / "vfs.json"
    vfs.write_text(
        json.dumps(
            {"version": 0, "use-external-names": False, "roots": mappings}, indent=2
        )
        + "\n"
    )
    for name, file, contents in contexts:
        context = next(c for c in commands if Path(c["file"]).name == file)
        original = (Path(context["directory"]) / context["file"]).resolve()
        wrapper = directory / (name + "-headers.c")
        wrapper.write_text(contents)
        argv = context.get("arguments") or shlex.split(context["command"])
        argv = [
            str(wrapper)
            if not a.startswith("-")
            and (Path(context["directory"]) / a).resolve() == original
            else a
            for a in argv
        ]
        commands.append(
            {
                "directory": context["directory"],
                "file": str(wrapper),
                "arguments": [*argv, "-I" + str(source), "-ivfsoverlay", str(vfs)],
            }
        )
    (build / "compile_commands.indexer.json").write_text(
        json.dumps(commands, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
