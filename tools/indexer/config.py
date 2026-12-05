"""Load and validate project settings independently of Clang."""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .preparation import validate_recipe

LIST_KEYS = {
    "source_link_exclude",
    "license_files",
    "headers",
    "translation_units",
    "include_dirs",
    "defines",
    "reference_globs",
    "clang_args",
    "abi_scopes",
    "source_globs",
    "exclude_globs",
    "header_globs",
    "translation_unit_globs",
}
STRING_KEYS = {"source", "output", "id", "label", "standard"}
OPTIONAL_KEYS = {
    "target",
    "license",
    "abi",
    "annotations",
    "source_url_template",
    "source_revision",
    "source_label",
    "compilation_database",
    "cache_dir",
    "build_dir",
}
KEYS = (
    LIST_KEYS
    | STRING_KEYS
    | OPTIONAL_KEYS
    | {"references", "allow_partial", "jobs", "build", "prepare"}
)
DEFAULTS = {
    "license_files": [],
    "output": "public/data",
    "headers": [],
    "translation_units": [],
    "standard": "c17",
    "target": None,
    "include_dirs": [],
    "defines": [],
    "reference_globs": ["**/*.c"],
    "clang_args": [],
    "references": True,
    "license": None,
    "abi": None,
    "annotations": None,
    "abi_scopes": [],
    "source_url_template": None,
    "source_revision": None,
    "source_label": None,
    "source_link_exclude": [],
    "compilation_database": None,
    "cache_dir": None,
    "allow_partial": False,
    "jobs": min(4, os.cpu_count() or 1),
    "build": None,
    "build_dir": None,
    "prepare": False,
    "source_globs": ["**/*"],
    "exclude_globs": [],
    "header_globs": [],
    "translation_unit_globs": [],
}


@dataclass(frozen=True)
class Config:
    source: Path
    output: Path
    dataset_id: str
    label: str
    headers: tuple[Path, ...]
    translation_units: tuple[Path, ...]
    include_dirs: tuple[Path, ...]
    defines: tuple[str, ...]
    standard: str
    target: str | None
    clang_args: tuple[str, ...]
    reference_files: tuple[Path, ...]
    reference_globs: tuple[str, ...]
    license: Path | None
    license_files: tuple[Path, ...]
    abi: Path | None
    abi_scopes: tuple[str, ...]
    source_link: dict[str, str | list[str]] | None
    annotations: Path | None
    compilation_database: Path | None
    cache_dir: Path | None
    analyze_references: bool
    allow_partial: bool
    jobs: int
    build: dict | None
    build_directory: Path | None
    build_inputs: tuple[tuple[str, Path], ...]
    profile_directory: Path
    prepare: bool
    source_globs: tuple[str, ...]
    exclude_globs: tuple[str, ...]
    header_globs: tuple[str, ...]
    translation_unit_globs: tuple[str, ...]
    command_analysis: bool


def source_link_settings(values):
    template = values["source_url_template"]
    if template is None:
        if (
            values["source_revision"] is not None
            or values["source_label"] is not None
            or values["source_link_exclude"]
        ):
            raise ValueError(
                "source_revision, source_label and source_link_exclude require source_url_template"
            )
        return None
    expanded = template
    for key in ("revision", "path", "line"):
        expanded = expanded.replace("{" + key + "}", "example")
    url = urlsplit(expanded)
    if (
        "{path}" not in template
        or any(c in expanded for c in "{}\r\n\t")
        or url.scheme not in ("http", "https")
        or not url.hostname
        or any(c.isspace() for c in url.netloc)
    ):
        raise ValueError(
            "source_url_template must be an HTTP(S) URL containing {path}; "
            "only {revision}, {path} and {line} placeholders are supported"
        )
    link = {"urlTemplate": template}
    for key in ("revision", "label"):
        if values[f"source_{key}"] is not None:
            link[key] = values[f"source_{key}"]
    if values["source_link_exclude"]:
        for pattern in values["source_link_exclude"]:
            path = pattern.removesuffix("/**")
            if not path or any(c in path for c in "*?[]\\"):
                raise ValueError(
                    "source_link_exclude entries must be file paths or directory/**"
                )
        link["exclude"] = values["source_link_exclude"]
    return link


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate configuration key: {key}")
        result[key] = value
    return result


def load_json(text):
    values = json.loads(text, object_pairs_hook=unique_keys)
    validate_values(values)
    return values


def validate_values(values):
    if not isinstance(values, dict):
        raise ValueError("Configuration must be a JSON object")
    unknown = values.keys() - KEYS
    if unknown:
        raise ValueError(f"Unknown configuration keys: {', '.join(sorted(unknown))}")
    for key, value in values.items():
        if key == "build":
            validate_recipe(value)
            continue
        if key in LIST_KEYS:
            valid = isinstance(value, list) and all(valid_string(v) for v in value)
        elif key in ("references", "allow_partial", "prepare"):
            valid = isinstance(value, bool)
        elif key == "jobs":
            valid = type(value) is int and value > 0
        else:
            valid = (key in OPTIONAL_KEYS and value is None) or valid_string(value)
        if not valid:
            expected = (
                "an array of nonempty strings"
                if key in LIST_KEYS
                else "a boolean"
                if key in ("references", "allow_partial", "prepare")
                else "a positive integer"
                if key == "jobs"
                else "a nonempty string or null"
                if key in OPTIONAL_KEYS
                else "a nonempty string"
            )
            raise ValueError(f"{key} must be {expected}")


def valid_string(value):
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def resolve_config(overrides, configured=None, config_directory=None):
    configured = {} if configured is None else configured
    validate_values(configured)
    validate_values(overrides)
    values = {**DEFAULTS, **configured, **overrides}
    if (
        values["compilation_database"]
        and "reference_globs" not in configured.keys() | overrides.keys()
    ):
        values["reference_globs"] = ["**/*"]
    for key in (
        "source_link_exclude",
        "source_globs",
        "exclude_globs",
        "header_globs",
        "translation_unit_globs",
    ):
        for pattern in values[key]:
            if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
                raise ValueError(f"{key} must be relative to source: {pattern}")
    if not values["source_globs"]:
        raise ValueError("source_globs must not be empty")
    if (values["prepare"] or values["build_dir"]) and not values["build"]:
        raise ValueError("prepare and build_dir require a build recipe")
    source_link = source_link_settings(values)
    for key in ("source", "id", "label"):
        if not values.get(key):
            raise ValueError(f"{key} is required (use CLI arguments or --config)")
    if (
        not values["headers"]
        and not values["translation_units"]
        and not values["compilation_database"]
        and not values["header_globs"]
        and not values["translation_unit_globs"]
    ):
        raise ValueError(
            "headers, translation_units or compilation_database is required"
        )
    if values["compilation_database"]:
        conflicts = [
            key
            for key in (
                "translation_units",
                "translation_unit_globs",
                "include_dirs",
                "defines",
                "target",
                "standard",
            )
            if key in configured.keys() | overrides.keys() and values[key]
        ]
        if conflicts:
            raise ValueError(
                "compilation_database supplies file selection and compiler settings; "
                f"remove {', '.join(conflicts)} (use clang_args for explicit parser overrides)"
            )
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", values["id"]):
        raise ValueError(
            "id must start with a letter or digit and contain only letters, "
            "digits, dots, underscores or hyphens"
        )
    cwd = Path.cwd()
    config_directory = config_directory or cwd

    def external_path(key):
        base = config_directory if key in configured and key not in overrides else cwd
        return (base / values[key]).resolve()

    source, output = external_path("source"), external_path("output")
    if not source.is_dir():
        raise ValueError(f"Source directory does not exist: {source}")
    if output.exists() and not output.is_dir():
        raise ValueError(f"Output is not a directory: {output}")
    if not (output / values["id"]).resolve().is_relative_to(output):
        raise ValueError("Dataset output must stay inside the output directory")

    def entry_files(key, label):
        paths = tuple(dict.fromkeys((source / p).resolve() for p in values[key]))
        for path in paths:
            generated = values["prepare"] and not path.exists()
            if (not path.is_file() and not generated) or not path.is_relative_to(
                source
            ):
                raise ValueError(
                    f"{label} must be a file inside the source directory: {path}"
                )
            if any(c in path.as_posix() for c in '"\r\n'):
                raise ValueError(
                    f"{label} path cannot contain quotes or newlines: {path}"
                )
        return paths

    build_directory = None
    build_inputs = []
    if values["build"]:
        default_build = (source / values["build"]["directory"]).resolve()
        build_directory = (
            external_path("build_dir") if values["build_dir"] else default_build
        )
        for destination, name in values["build"].get("inputs", {}).items():
            file = (config_directory / name).resolve()
            if not file.is_file():
                raise ValueError(f"Profile build input does not exist: {file}")
            build_inputs.append((destination, file))
    headers = entry_files("headers", "Header")
    translation_units = entry_files("translation_units", "Translation unit")
    database = (
        (source / values["compilation_database"]).resolve()
        if values["compilation_database"]
        else None
    )
    if (
        database
        and build_directory
        and values["build_dir"]
        and "compilation_database" not in overrides
    ):
        if database.is_relative_to(default_build):
            database = build_directory / database.relative_to(default_build)
    if database and not database.is_file() and not values["prepare"]:
        raise ValueError(f"Compilation database does not exist: {database}")
    cache_dir = external_path("cache_dir") if values["cache_dir"] else None
    if cache_dir and cache_dir.exists() and not cache_dir.is_dir():
        raise ValueError(f"Cache path is not a directory: {cache_dir}")
    includes = tuple((source / p).resolve() for p in values["include_dirs"])
    if build_directory and values["build_dir"] and default_build != source:
        includes = tuple(
            build_directory / path.relative_to(default_build)
            if path.is_relative_to(default_build)
            else path
            for path in includes
        )
    for directory in includes:
        generated = (
            values["prepare"]
            and (
                directory.is_relative_to(source)
                or (build_directory and directory.is_relative_to(build_directory))
            )
            and not directory.exists()
        )
        if not directory.is_dir() and not generated:
            raise ValueError(f"Include directory does not exist: {directory}")

    files = set()
    for pattern in [] if database else values["reference_globs"]:
        if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            raise ValueError(f"Reference glob must be relative to source: {pattern}")
        if not values["references"]:
            continue
        matches = [p.resolve() for p in source.glob(pattern) if p.is_file()]
        if not matches and "reference_globs" in configured.keys() | overrides.keys():
            raise ValueError(f"No source files match reference glob: {pattern}")
        for path in matches:
            if not path.is_relative_to(source):
                raise ValueError(
                    f"Reference file is outside the source directory: {path}"
                )
            files.add(path)

    license_file = (source / values["license"]).resolve() if values["license"] else None
    license_files = tuple(
        (
            (Path(config_directory or Path.cwd()) / name.removeprefix("@profile/"))
            if name.startswith("@profile/")
            else source / name
        ).resolve()
        for name in values["license_files"]
    )
    abi = external_path("abi") if values["abi"] else None
    annotations = external_path("annotations") if values["annotations"] else None
    for path in (license_file, *license_files, abi, annotations):
        if path and not path.is_file():
            raise ValueError(f"Input file does not exist: {path}")
    if abi and not values["abi_scopes"]:
        raise ValueError("abi_scopes / --abi-scope is required with an ABI archive")
    for scope in values["abi_scopes"]:
        if not re.fullmatch(r"[a-zA-Z0-9_]+", scope):
            raise ValueError(f"Invalid ABI scope: {scope}")

    return Config(
        source=source,
        output=output,
        dataset_id=values["id"],
        label=values["label"],
        headers=headers,
        translation_units=translation_units,
        include_dirs=includes,
        defines=tuple(values["defines"]),
        standard=values["standard"],
        target=values["target"],
        clang_args=tuple(values["clang_args"]),
        reference_files=tuple(sorted(files)),
        reference_globs=tuple(values["reference_globs"]),
        license=license_file,
        license_files=license_files,
        abi=abi,
        abi_scopes=tuple(dict.fromkeys(values["abi_scopes"])),
        source_link=source_link,
        annotations=annotations,
        compilation_database=database,
        cache_dir=cache_dir,
        analyze_references=values["references"],
        allow_partial=values["allow_partial"],
        jobs=values["jobs"],
        build=values["build"],
        build_directory=build_directory,
        build_inputs=tuple(build_inputs),
        profile_directory=config_directory.resolve(),
        prepare=values["prepare"],
        source_globs=tuple(values["source_globs"]),
        exclude_globs=tuple(values["exclude_globs"]),
        header_globs=tuple(values["header_globs"]),
        translation_unit_globs=tuple(values["translation_unit_globs"]),
        command_analysis=bool(
            values["compilation_database"]
            or values["header_globs"]
            or values["translation_unit_globs"]
            or values["cache_dir"]
            or values["allow_partial"]
            or "jobs" in configured.keys() | overrides.keys()
        ),
    )
