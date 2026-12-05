"""Validate and run explicit, versioned build recipes from analysis profiles."""

import json
import shutil
import subprocess
from pathlib import Path


def relative_path(value):
    return (
        isinstance(value, str)
        and bool(value)
        and not Path(value).is_absolute()
        and ".." not in Path(value).parts
    )


def validate_recipe(recipe):
    if recipe is None:
        return
    if not isinstance(recipe, dict):
        raise ValueError("build must be an object")
    unknown = recipe.keys() - {
        "directory",
        "revision",
        "commands",
        "inputs",
        "configuration_files",
    }
    if unknown:
        raise ValueError(f"Unknown build keys: {', '.join(sorted(unknown))}")
    if not relative_path(recipe.get("directory")):
        raise ValueError("build.directory must be a source-relative directory")
    revision = recipe.get("revision")
    if revision is not None and (
        not isinstance(revision, str)
        or len(revision) not in (40, 64)
        or any(c not in "0123456789abcdef" for c in revision)
    ):
        raise ValueError("build.revision must be a full commit ID")
    commands = recipe.get("commands")
    if not isinstance(commands, list) or not commands:
        raise ValueError("build.commands must be a nonempty list")
    for command in commands:
        if (
            not isinstance(command, dict)
            or command.keys() - {"argv", "cwd"}
            or command.get("cwd", "build") not in ("build", "source")
            or not isinstance(command.get("argv"), list)
            or not command["argv"]
            or not all(
                isinstance(a, str) and a and "\0" not in a for a in command["argv"]
            )
        ):
            raise ValueError(
                "Each build command needs argv and an optional build/source cwd"
            )
    inputs = recipe.get("inputs", {})
    if not isinstance(inputs, dict) or not all(
        relative_path(dest) and isinstance(src, str) and src
        for dest, src in inputs.items()
    ):
        raise ValueError(
            "build.inputs must map build-relative destinations to profile-relative files"
        )
    files = recipe.get("configuration_files", [])
    if not isinstance(files, list) or not all(relative_path(p) for p in files):
        raise ValueError("build.configuration_files must be build-relative paths")


def verify_revision(config):
    expected = config.build.get("revision") if config.build else None
    if expected:
        process = subprocess.run(
            ["git", "-C", str(config.source), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
        )
        if process.returncode or process.stdout.strip() != expected:
            raise ValueError(f"This profile requires source commit {expected}")


def prepare_build(config, progress=None):
    verify_revision(config)
    build = config.build_directory
    build.mkdir(parents=True, exist_ok=True)
    for destination, source in config.build_inputs:
        target = (build / destination).resolve()
        if not target.is_relative_to(build):
            raise ValueError(f"Build input escapes its directory: {destination}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    log_path = build / "struct-explorer-build.log"
    replacements = {
        "{source}": str(config.source),
        "{build}": str(build),
        "{profile}": str(config.profile_directory),
    }
    with log_path.open("w", encoding="utf-8") as log:
        for index, step in enumerate(config.build["commands"]):
            args = []
            for argument in step["argv"]:
                for key, value in replacements.items():
                    argument = argument.replace(key, value)
                args.append(argument)
            cwd = config.source if step.get("cwd") == "source" else build
            log.write(json.dumps({"argv": args, "cwd": str(cwd)}) + "\n")
            log.flush()
            if progress:
                progress(
                    f"{config.dataset_id}: build step {index + 1}/{len(config.build['commands'])}"
                )
            result = subprocess.run(args, cwd=cwd, stdout=log, stderr=log)
            if result.returncode:
                raise RuntimeError(
                    f"Build step {index + 1} failed with exit {result.returncode}; see {log_path}"
                )
    if config.compilation_database and not config.compilation_database.is_file():
        raise RuntimeError(
            f"Build recipe did not produce {config.compilation_database}; see {log_path}"
        )


def configuration_snapshot(config):
    if not config.build:
        return None
    files = {}
    for relative in config.build.get("configuration_files", []):
        path = (config.build_directory / relative).resolve()
        if not path.is_relative_to(config.build_directory):
            raise ValueError(f"Configuration file escapes build directory: {relative}")
        if not path.is_file():
            raise ValueError(f"Build configuration file is missing: {path}")
        text = path.read_text(errors="replace")
        text = text.replace(str(config.build_directory), "{build}").replace(
            str(config.source), "{source}"
        )
        files[relative] = text
    return {
        "recipe": config.build,
        "inputs": {name: path.read_text() for name, path in config.build_inputs},
        "configuration": files,
    }
