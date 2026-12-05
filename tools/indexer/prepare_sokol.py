"""Prepare Sokol adapter headers and analysis commands without building libraries."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

DCIMGUI_REVISION = "2c0e382fc10771bbd5dac15fc34f7fab84f87917"
SPINE_REVISION = "5cb78e77d3711ddcd80c7bd043bb11cf70fcc88c"


def read_url(url):
    request = Request(url, headers={"User-Agent": "struct-explorer-indexer"})
    with urlopen(request, timeout=60) as response:
        return response.read()


def download(task):
    url, path = task
    if path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    contents = read_url(url)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(contents)
    temporary.replace(path)


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    build.mkdir(parents=True, exist_ok=True)
    cimgui = build / "deps" / f"dcimgui-{DCIMGUI_REVISION}"
    spine = build / "deps" / f"spine-{SPINE_REVISION}"
    listing = spine / "headers.json"
    download(
        (
            "https://api.github.com/repos/EsotericSoftware/spine-runtimes/contents/"
            f"spine-c/spine-c/include/spine?ref={SPINE_REVISION}",
            listing,
        )
    )
    tasks = [
        (
            f"https://raw.githubusercontent.com/floooh/dcimgui/{DCIMGUI_REVISION}/src/{name}",
            cimgui / name,
        )
        for name in ("cimgui.h", "imconfig.h")
    ]
    for entry in json.loads(listing.read_text()):
        if entry["type"] == "file" and entry["name"].endswith(".h"):
            tasks.append(
                (
                    "https://raw.githubusercontent.com/EsotericSoftware/spine-runtimes/"
                    f"{SPINE_REVISION}/spine-c/spine-c/include/spine/{entry['name']}",
                    spine / "spine" / entry["name"],
                )
            )
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(download, tasks))

    # These utility headers have no bindgen implementation entry point.
    wrappers = {
        "sokol_color.c": '#include "sokol_gfx.h"\n#define SOKOL_COLOR_IMPL\n'
        '#include "sokol_color.h"\n',
        "sokol_fontstash.c": "#include <stdlib.h>\n#define FONTSTASH_IMPLEMENTATION\n"
        '#include "fontstash.h"\n'
        '#include "sokol_gfx.h"\n#include "sokol_gl.h"\n'
        '#define SOKOL_FONTSTASH_IMPL\n#include "sokol_fontstash.h"\n',
        "sokol_spine.c": '#include "spine/spine.h"\n#include "sokol_gfx.h"\n'
        '#define SOKOL_SPINE_IMPL\n#include "sokol_spine.h"\n',
    }
    for name, text in wrappers.items():
        (build / name).write_text(text)
    arguments = [
        "clang",
        "-x",
        "c",
        "-std=gnu11",
        "--target=x86_64-pc-linux-gnu",
        "-DIMPL",
        "-DSOKOL_GLCORE",
        *(
            f"-I{path}"
            for path in (source, source / "util", source / "tests/ext", cimgui, spine)
        ),
    ]
    files = sorted((source / "bindgen/impl").glob("*.c"))
    files.extend(build / name for name in wrappers)
    commands = [
        {
            "directory": str(source),
            "file": str(file),
            "arguments": [*arguments, "-c", str(file)],
        }
        for file in files
    ]
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    (build / "dependencies.json").write_text(
        json.dumps(
            {"dcimgui": DCIMGUI_REVISION, "spine-runtimes": SPINE_REVISION}, indent=2
        )
        + "\n"
    )
    print(f"Prepared {len(commands)} Sokol analysis commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
