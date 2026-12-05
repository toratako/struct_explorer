"""Select project declarations without changing the headers Clang can read."""

from functools import cache, lru_cache
from pathlib import PurePosixPath


@lru_cache(maxsize=128)
def scope_patterns(patterns):
    literals = set()
    globs = []
    for pattern in patterns:
        if any(character in pattern for character in "*?["):
            globs.append(pattern)
        else:
            literals.add(PurePosixPath(pattern).as_posix())
    return frozenset(literals), tuple(globs)


def matches(path, patterns):
    candidate = PurePosixPath(path)
    literals, globs = scope_patterns(tuple(patterns))
    # Reviewed per-header exclusions are exact paths. Avoid compiling thousands
    # of literal paths as globs for every native input and declaration file.
    return candidate.as_posix() in literals or any(
        candidate.full_match(pattern) for pattern in globs
    )


def belongs_to_project(path, config):
    return (
        bool(path)
        and matches(path, config.source_globs)
        and not matches(path, config.exclude_globs)
    )


def select_records(records, references, config):
    @cache
    def owned(file):
        # Many template instances and field references share one source file.
        # Ownership is fixed for this selection pass, including excluded files.
        return belongs_to_project(file, config)

    selected = {
        record["id"]: record
        for record in records
        if record["kind"] != "typedef" and owned(record["location"]["file"])
    }
    neighbors = {id_: set() for id_ in selected}
    for id_, record in selected.items():
        for field in record["fields"]:
            targets = (
                [field["target"]]
                if field["target"]
                else field.get("targetVariants", [])
            )
            for target in targets:
                if target in selected:
                    neighbors[id_].add(target)
                    neighbors[target].add(id_)
    keep = {id_ for id_, record in selected.items() if not record.get("functionLocal")}
    pending = list(keep)
    while pending:
        for neighbor in neighbors[pending.pop()] - keep:
            keep.add(neighbor)
            pending.append(neighbor)
    result = []
    field_ids = set()
    for id_, record in selected.items():
        if id_ not in keep:
            continue
        record.pop("functionLocal", None)
        for field in record["fields"]:
            if field["target"] not in keep:
                field["target"] = None
            variants = [t for t in field.pop("targetVariants", []) if t in keep]
            if len(variants) == 1:
                field["target"] = variants[0]
            elif variants:
                field["targetVariants"] = variants
            field_ids.add(field["id"])
        result.append(record)
    refs = {
        id_: kept
        for id_, items in references.items()
        if id_ in field_ids and (kept := [r for r in items if owned(r["file"])])
    }
    files = {
        location["file"]
        for record in result
        for location in [record["location"], *(f["location"] for f in record["fields"])]
        if location["file"]
    }
    files.update(ref["file"] for items in refs.values() for ref in items)
    return result, refs, files
