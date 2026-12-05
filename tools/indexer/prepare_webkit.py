"""Generate WebKit sources without unrelated library ordering on text generators."""

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

TEXT_GENERATORS = (
    "generate-inspector-protocol-bindings.py",
    "jsmin.py",
    "xxd.pl",
    "generate-log-declarations.py",
    "GeneratePreferences.rb",
    "GenerateSecurityFlags.rb",
    "glib-mkenums",
    "generate-api-header.py",
    "make-css-file-arrays.pl",
    "wayland-scanner",
    "generate-message-receiver.py",
    "generate-bindings.pl",
    "generate-serializers.py",
    "generate-combined-inspector-json.py",
    "glib-compile-resources",
    "generate-modern-media-controls-gresource-manifest.py",
    "generate-pdfjs-resource-manifest.py",
)
ORDER_ONLY_LIBRARIES = {
    "Source/WebCore/WebCore",
    "lib/libjavascriptcoregtk-6.0.so",
    "lib/libANGLE.a",
    "lib/libGLESv2.a",
    "lib/libPAL.a",
    "lib/libSkia.a",
    "lib/libxdgmime.a",
}


def prepare_flite_headers(build):
    values = {
        key.split(":", 1)[0]: value
        for line in (build / "CMakeCache.txt").read_text().splitlines()
        if "=" in line and not line.startswith(("#", "//"))
        for key, value in [line.split("=", 1)]
    }
    if values.get("USE_FLITE") != "ON":
        return
    include = Path(values["Flite_INCLUDE_DIR"]).resolve()
    if not (include / "flite.h").is_file():
        raise ValueError(f"Flite headers are missing: {include}")
    # FindFlite adds the inner SDK include directory. WebCore also uses
    # <flite/flite.h>, whose parent is implicit only for a system installation.
    # The build directory is already an include root; expose the real SDK there.
    link = build / "flite"
    if link.exists() or link.is_symlink():
        if link.resolve() != include:
            raise ValueError(f"Conflicting Flite include directory: {link}")
    else:
        link.symlink_to(include, target_is_directory=True)


def generator_manifest(text, commands, build):
    known = {row["output"]: row["command"] for row in commands}
    result = []
    for line in text.splitlines(keepends=True):
        if line.startswith("build ") and ": CUSTOM_COMMAND " in line and " || " in line:
            before, order = line.rstrip("\n").split(" || ", 1)
            output = before[6:].split(": CUSTOM_COMMAND", 1)[0].split()[0]
            command = known.get(output, "")
            tokens = shlex.split(command)
            if tokens[:1] == ["/bin/sh"] and len(tokens) > 1:
                command += "\n" + (build / tokens[1]).read_text()
            if any(generator in command for generator in TEXT_GENERATORS):
                # These reviewed text generators read their listed source/data
                # inputs, not linked product libraries. Preserve every real
                # input and command, including native executable generators.
                dependencies = order.split()
                if ORDER_ONLY_LIBRARIES.intersection(dependencies):
                    dependencies = [
                        value
                        for value in dependencies
                        if value not in ORDER_ONLY_LIBRARIES
                    ]
                    line = (
                        before
                        + (" || " + " ".join(dependencies) if dependencies else "")
                        + "\n"
                    )
        result.append(line)
    return "".join(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("build", type=Path)
    parser.add_argument("profile", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    prepare_flite_headers(build)
    commands = json.loads(
        subprocess.check_output(
            ["ninja", "-C", str(build), "-t", "compdb", "CUSTOM_COMMAND"], text=True
        )
    )
    original = (build / "build.ninja").read_text()
    manifest = build / "struct-explorer-generators.ninja"
    manifest.write_text(generator_manifest(original, commands, build))
    subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("prepare_ninja_sources.py")),
            str(build),
            "--source",
            str(args.source.resolve()),
            "--profile",
            str(args.profile.resolve()),
            "--manifest",
            str(manifest),
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
