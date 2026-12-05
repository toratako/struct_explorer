"""Prepare Apache's default Unix modules and their compilation database."""

import argparse
import json
import re
import subprocess
from pathlib import Path

from capture_make import parse_log

APR_REVISION = "443b3891cde6876236d544536aa23dec3bd6b302"


def run(args, cwd):
    subprocess.run([str(arg) for arg in args], cwd=cwd, check=True)


def prepare(source, build):
    source, build = source.resolve(), build.resolve()
    dependency = build / "struct-explorer-deps/apr"
    if not (dependency / ".git").exists():
        dependency.mkdir(parents=True, exist_ok=True)
        run(["git", "init", "-q"], dependency)
        run(
            [
                "git",
                "fetch",
                "--depth=1",
                "https://github.com/apache/apr.git",
                APR_REVISION,
            ],
            dependency,
        )
        run(["git", "checkout", "--detach", APR_REVISION], dependency)
    actual = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=dependency, text=True
    ).strip()
    if actual != APR_REVISION:
        raise ValueError(f"APR must be at {APR_REVISION}")
    installed = build / "struct-explorer-deps/apr-install"
    run(["./buildconf"], dependency)
    run(["./configure", f"--prefix={installed}"], dependency)
    run(["make", "-j4"], dependency)
    run(["make", "install"], dependency)
    run(["./buildconf", f"--with-apr={dependency}"], source)
    run([str(source / "configure"), f"--with-apr={installed}/bin/apr-2-config"], build)
    run(["make", "-C", build / "server", "test_char.h", "exports.c"], build)
    result = subprocess.run(
        ["make", "-nkw", "-j1"], cwd=build, capture_output=True, text=True
    )
    log = build / "compile_commands.make.log"
    log.write_text(result.stdout + result.stderr)
    # Recursive Make cannot see libraries that its dry run only printed.
    # Reject other missing prerequisites; silently accepting them loses TUs.
    failures = [line for line in result.stderr.splitlines() if "***" in line]
    if result.returncode and (
        not failures
        or any(
            not re.search(r"No rule to make target '[^']+\.la'|\] Error [12]$", line)
            for line in failures
        )
    ):
        raise RuntimeError(f"Make command capture failed; see {log}")
    commands = parse_log(result.stdout, build)
    missing = [entry["file"] for entry in commands if not Path(entry["file"]).is_file()]
    if missing:
        raise ValueError(f"Build sources are missing: {missing}")
    (build / "compile_commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"Prepared {len(commands)} Apache compiler commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.build)


if __name__ == "__main__":
    main()
