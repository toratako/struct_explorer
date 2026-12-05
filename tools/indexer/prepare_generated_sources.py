"""Generate missing sources selected by a captured Make build."""

import argparse
import json
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=("php", "bash", "ffmpeg"))
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    commands = json.loads((source / "compile_commands.json").read_text())
    missing = sorted(
        {Path(c["file"]) for c in commands if not Path(c["file"]).is_file()}
    )
    if args.project == "bash":
        if any(p.parent != source / "builtins" for p in missing):
            raise ValueError(f"Unexpected missing Bash sources: {missing}")
        subprocess.run(
            [
                "make",
                "-C",
                str(source / "builtins"),
                "pipesize.h",
                *[p.name for p in missing],
            ],
            check=True,
        )
    elif args.project == "ffmpeg" and missing:
        targets = [p.relative_to(source) for p in missing]
        for target in targets:
            (source / target).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["make", "-j4", *map(str, targets)],
            cwd=source,
            check=True,
        )
    elif missing:
        subprocess.run(["make", "-j4", *map(str, missing)], cwd=source, check=True)


if __name__ == "__main__":
    main()
