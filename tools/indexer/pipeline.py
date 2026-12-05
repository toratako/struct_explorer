"""Coordinate analysis and snapshot writing independently of CLI presentation."""

import subprocess

from plugins.indexer import prepare_plugins

from .annotations import resolve_annotations, validate_annotation_evidence
from .licenses import read_license_bundle
from .preparation import configuration_snapshot, prepare_build, verify_revision
from .selection import select_records
from .snapshot import read_manifest, write_dataset, write_snapshot_json, write_sources
from .source_metadata import normalize_metadata


def git(root, *args):
    try:
        p = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True
        )
    except FileNotFoundError:
        return "unknown"
    return p.stdout.strip() if p.returncode == 0 else "unknown"


def _references(ex, config, args, progress, units):
    from .declarations import cx

    root = config.source
    skipped, parsed = [], 0
    files = config.reference_files
    for i, file in enumerate(files):
        unit = units.get(file) or ex.index.parse(str(file), args=args)
        errors = [
            str(d).replace(str(root) + "/", "")
            for d in unit.diagnostics
            if d.severity >= cx.Diagnostic.Error
        ]
        if errors:
            relative = file.relative_to(root).as_posix()
            skipped.append({"file": relative, "errors": errors})
            if progress:
                progress(f"Skipped {relative}: {errors[0]}")
        else:
            ex.references(unit)
            parsed += 1
        if progress and (i + 1) % 40 == 0:
            progress(f"{config.dataset_id}: references {i + 1}/{len(files)}")
    refdata = {
        key: sorted(value.values(), key=lambda x: (x["file"], x["line"], x["column"]))
        for key, value in ex.refs.items()
    }
    return refdata, {"parsed": parsed, "total": len(files), "skipped": skipped}


def extract(config, progress=None):
    # Help and configuration validation do not require the Clang bindings.
    from .declarations import (
        Extractor,
        compiler_args,
        compiler_version,
        cx,
        target_triple,
    )

    root, output = config.source, config.output
    # Read optional inputs and existing metadata before changing any output files.
    license_text = read_license_bundle(root, config.license, config.license_files)
    plugin_data = prepare_plugins(config)
    manifest = read_manifest(output)
    if config.prepare:
        prepare_build(config, progress)
    for directory in config.include_dirs:
        if not directory.is_dir():
            raise ValueError(f"Include directory does not exist: {directory}")
    for path in (*config.headers, *config.translation_units):
        if not path.is_file():
            raise ValueError(f"Analysis input does not exist: {path}")
    verify_revision(config)
    validate_annotation_evidence(config.annotations, root)
    build_configuration = configuration_snapshot(config)
    args = compiler_args(config)
    analysis_coverage = None
    commands = None
    if config.command_analysis:
        from .build import analyze_build

        records, refdata, source_files, analysis_coverage, targets, commands = (
            analyze_build(config, progress)
        )
        target = ", ".join(targets)
        if config.compilation_database:
            args = ["-fparse-all-comments", *config.clang_args]
        coverage = analysis_coverage["references"]
    else:
        ex = Extractor(root)
        entry = "".join(
            f'#include "{header.as_posix()}"\n' for header in config.headers
        )
        tu = ex.index.parse(
            "explorer.c", args=args, unsaved_files=[("explorer.c", entry)]
        )
        errors = [str(d) for d in tu.diagnostics if d.severity >= cx.Diagnostic.Error]
        if errors:
            raise RuntimeError("Header analysis failed:\n" + "\n".join(errors))
        ex.collect(tu)
        units = {}
        for file in config.translation_units:
            unit = ex.index.parse(str(file), args=args)
            errors = [
                str(d) for d in unit.diagnostics if d.severity >= cx.Diagnostic.Error
            ]
            if errors:
                raise RuntimeError(
                    f"Translation unit analysis failed ({file.relative_to(root)}):\n"
                    + "\n".join(errors)
                )
            ex.collect(unit)
            units[file] = unit
            if progress:
                progress(f"Collected types: {file.relative_to(root)}")
        ex.materialize()
        records = sorted(ex.records.values(), key=lambda r: (r["anonymous"], r["name"]))
        refdata, coverage = _references(ex, config, args, progress, units)
        records, refdata, files = select_records(records, refdata, config)
        source_files = {path: ex.sources[path] for path in files}
        target = target_triple(tu)
    normalize_metadata(records, source_files)
    try:
        annotations = resolve_annotations(
            config.annotations, records, root, source_files
        )
    except ValueError as error:
        if analysis_coverage is not None:
            error.details = {
                **getattr(error, "details", {}),
                "analysisCoverage": analysis_coverage,
            }
        raise
    meta = {
        "id": config.dataset_id,
        "label": config.label,
        "version": git(root, "describe", "--tags", "--always"),
        "commit": git(root, "rev-parse", "HEAD"),
        "target": target,
        "compilerArgs": [a.replace(str(root), "<source>") for a in args],
        "compiler": compiler_version(),
        "sourceStatus": git(root, "status", "--porcelain", "--untracked-files=no"),
        "headers": [p.relative_to(root).as_posix() for p in config.headers],
        "referenceCoverage": coverage,
    }
    if config.translation_units:
        meta["translationUnits"] = [
            p.relative_to(root).as_posix() for p in config.translation_units
        ]
    if analysis_coverage is not None:
        meta["analysisCoverage"] = analysis_coverage
    meta["sourceScope"] = {
        "include": list(config.source_globs),
        "exclude": list(config.exclude_globs),
    }
    out = output / config.dataset_id
    try:
        sources = write_sources(out, source_files)
        if commands is not None:
            meta["compilationDatabase"] = write_snapshot_json(
                out,
                "compilation.json",
                {
                    "commands": commands,
                    "coverage": analysis_coverage,
                    "build": build_configuration,
                },
            )
        data = {
            "schemaVersion": 1,
            "meta": meta,
            "records": records,
            "references": refdata,
            "sources": sources,
        }
        if annotations:
            data["annotations"] = annotations
        write_dataset(
            output, data, license_text, manifest, plugin_data, config.source_link
        )
    except OSError as error:
        raise RuntimeError(
            f"Could not finish writing {output}: {error}. Output may be partially updated; fix the error and rerun the same command."
        ) from error
    result = {
        "schemaVersion": 1,
        "status": "partial"
        if coverage["skipped"]
        or (analysis_coverage and not analysis_coverage["complete"])
        else "ok",
        "dataset": config.dataset_id,
        "output": str(out),
        "manifest": str(output / "manifest.json"),
        "types": len(records),
        "references": sum(map(len, refdata.values())),
        "referenceCoverage": meta["referenceCoverage"],
    }
    if analysis_coverage is not None:
        result["analysisCoverage"] = analysis_coverage
    return result
