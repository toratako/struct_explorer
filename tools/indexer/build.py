"""Analyze every build command with bounded AST lifetime and merge compatible types."""

import gzip
import hashlib
import json
import multiprocessing
import os
import re
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from .compilation import CompileCommand, read_commands
from .selection import belongs_to_project, matches, select_records

# Bump when extraction changes stored records, identities, aliases or references.
# Formatting and collection-scope changes do not invalidate parsed syntax.
PARSER_SCHEMA = 6
# C++-only extraction changes do not discard unchanged C translation units.
CPP_PARSER_SCHEMA = 10


class BuildAnalysisError(RuntimeError):
    def __init__(self, coverage):
        self.details = {"analysisCoverage": coverage}
        failed = coverage["skipped"]
        super().__init__(
            f"Build type analysis is incomplete: {coverage['parsed']}/{coverage['total']} commands parsed. "
            + "\n".join(f"{s['file']}: {s['errors'][0]}" for s in failed)
        )


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def command_is_cpp(command):
    language = (
        "c++"
        if (
            "++" in command.compiler
            or command.file.suffix
            in (".cc", ".cpp", ".cxx", ".c++", ".C", ".mm", ".ii", ".hpp", ".hh")
            or any("++" in a for a in command.arguments if a.startswith("-std="))
        )
        else "c"
    )
    inferred = language
    options = iter(command.arguments)
    for option in options:
        if option == "-x":
            language = next(options, language)
        elif option.startswith("-x") and len(option) > 2:
            language = option[2:]
        if language == "none":
            language = inferred
    return "++" in language


def stamp(path):
    stat = path.stat()
    return [stat.st_mtime_ns, stat.st_size]


@lru_cache(maxsize=4096)
def dependency_digest(path, metadata):
    # Generated headers are often rewritten unchanged during preparation.
    # Their contents, rather than a new mtime alone, determine AST validity.
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def overlay_fingerprint(command):
    """Track file-backed JSON VFS inputs; other overlays bypass the cache."""
    paths = []
    arguments = iter(command.arguments)
    for argument in arguments:
        if argument == "-ivfsoverlay":
            paths.append(next(arguments, ""))
        elif argument.startswith("-ivfsoverlay="):
            paths.append(argument.split("=", 1)[1])
    fingerprints = []
    try:
        for name in paths:
            path = (command.directory / name).resolve()
            contents = path.read_bytes()
            overlay = json.loads(contents)
            fingerprints.append([str(path), hashlib.sha256(contents).hexdigest()])
            base = path.parent if overlay.get("overlay-relative") else command.directory
            pending = list(overlay["roots"])
            while pending:
                entry = pending.pop()
                pending.extend(entry.get("contents", []))
                if "external-contents" in entry:
                    external = (base / entry["external-contents"]).resolve()
                    if not external.is_file():
                        return None
                    fingerprints.append(
                        [
                            str(external),
                            dependency_digest(str(external), tuple(stamp(external))),
                        ]
                    )
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return None
    return fingerprints


def dependencies_current(saved):
    hashes = saved["dependencyDigests"]
    for name, previous in saved["dependencies"].items():
        current = stamp(Path(name))
        if (
            current != previous
            and dependency_digest(name, tuple(current)) != hashes[name]
        ):
            return False
    return True


def relative_file(path, root, build_root):
    if path.is_relative_to(root):
        return path.relative_to(root).as_posix()
    return "@build/" + path.relative_to(build_root).as_posix()


def display_path(text, root, build_root):
    if build_root:
        text = text.replace(str(build_root), "<build>")
    return text.replace(str(root), "<source>")


@dataclass(frozen=True)
class BuildReport:
    coverage: dict
    commands: list


@dataclass(frozen=True)
class Analysis:
    records: list
    references: dict
    sources: dict
    target: str
    arguments: list
    reference_coverage: dict
    build: BuildReport | None


@dataclass(frozen=True)
class ParseCache:
    directory: Path
    parser_version: str
    key: str
    superset_key: str | None

    def load(self):
        for key in filter(None, (self.key, self.superset_key)):
            candidate = self.directory / f"{key}.json.gz"
            if not candidate.is_file():
                continue
            try:
                saved = json.loads(gzip.decompress(candidate.read_bytes()))
                if saved["key"] == key and dependencies_current(saved):
                    result = saved["result"]
                    if self.superset_key:
                        result["references"] = {}
                    return result
            except OSError, ValueError, KeyError, TypeError:
                pass
        return None

    def save(self, dependencies, result):
        dependency_stamps = {str(p): stamp(p) for p in dependencies}
        saved = {
            "key": self.key,
            "parser_version": self.parser_version,
            "dependencies": dependency_stamps,
            "dependencyDigests": {
                name: dependency_digest(name, tuple(metadata))
                for name, metadata in dependency_stamps.items()
            },
            "result": result,
        }
        cache = self.directory / f"{self.key}.json.gz"
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary = cache.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_bytes(
                gzip.compress(
                    json.dumps(saved, ensure_ascii=False).encode(),
                    compresslevel=3,
                    mtime=0,
                )
            )
            temporary.replace(cache)
        except OSError:
            pass


@dataclass(frozen=True)
class ParseTask:
    """One command to parse. Spawned workers receive it, so fields must pickle."""

    root: Path
    command: CompileCommand
    references: bool
    cache_dir: Path | None
    parser_version: str
    build_root: Path | None

    def cache(self):
        if not self.cache_dir:
            return None
        overlays = overlay_fingerprint(self.command)
        if overlays is None:
            return None
        parser_version = self.parser_version
        if command_is_cpp(self.command):
            parser_version = digest([parser_version, CPP_PARSER_SCHEMA])

        def key(references):
            parts = [
                str(self.root),
                str(self.command.file),
                self.command.arguments,
                references,
                parser_version,
                str(self.build_root) if self.build_root else None,
                self.command.contents,
                self.command.include_after,
            ]
            if overlays:
                parts.append(["vfs", overlays])
            return digest(parts)

        return ParseCache(
            self.cache_dir,
            parser_version,
            key(self.references),
            None if self.references else key(True),
        )


def parse_command(task):
    root, command, build_root = task.root, task.command, task.build_root
    cache = task.cache()
    if cache and (cached := cache.load()) is not None:
        return cached

    from .declarations import Extractor, cx, target_triple

    result = {
        "file": relative_file(command.file, root, build_root),
        "records": [],
        "references": {},
        "errors": [],
        "includes": [],
    }
    previous = Path.cwd()
    try:
        os.chdir(command.directory)
        ex = Extractor(root, unresolved_targets=True, build_root=build_root)
        contents = command.contents
        if command.include_after:
            if contents is None:
                contents = command.file.read_text()
            contents += "\n" + "".join(
                f'#include "{file}"\n' for file in command.include_after
            )
        tu = ex.index.parse(
            str(command.file),
            args=list(command.arguments),
            unsaved_files=[(str(command.file), contents)]
            if contents is not None
            else None,
        )
        result["errors"] = [
            str(d).replace(str(root) + "/", "")
            for d in tu.diagnostics
            if d.severity >= cx.Diagnostic.Error
        ]
        if result["errors"]:
            return result
        dependencies = {Path(str(i.include)).resolve() for i in tu.get_includes()}
        if command.contents is None:
            dependencies.add(command.file)
        result["includes"] = sorted(str(p) for p in dependencies)
        ex.collect(tu)
        ex.materialize()
        if task.references:
            ex.references(tu)
        result.update(
            records=list(ex.records.values()),
            references={key: list(refs.values()) for key, refs in ex.refs.items()},
            target=target_triple(tu),
            forwardOrigins=ex.forward_origins,
            forwardBindings=ex.forward_bindings,
        )
        if cache:
            cache.save(dependencies, result)
    except Exception as error:
        result["errors"] = [str(error).replace(str(root) + "/", "")]
    finally:
        os.chdir(previous)
    return result


def layout_type_spelling(text):
    if any(word in text for word in ("struct ", "union ", "enum ")):
        text = re.sub(r"\b(?:struct|union|enum)\s+(?=[\w(])", "", text)
    return re.sub(r"\b_Bool\b", "bool", text) if "_Bool" in text else text


def record_key(record):
    # References and comments do not affect whether two declarations describe
    # the same type. Incompatible layouts at one declaration stay separate.
    shape = {key: record[key] for key in ("id", "kind", "size", "align", "location")}
    shape["incomplete"] = record.get("incomplete", False)
    shape["fields"] = [
        {
            k: f[k]
            for k in ("name", "canonicalType", "offsetBits", "sizeBits", "bitfield")
        }
        for f in record["fields"]
    ]
    for field in shape["fields"]:
        # A C header can also be included by C++ instrumentation/plugins. Clang
        # spells the same types as `struct Node`/`Node` and `_Bool`/`bool`.
        field["canonicalType"] = layout_type_spelling(field["canonicalType"])
    if "values" in record:
        shape["values"] = [(v["name"], v["value"]) for v in record["values"]]
    return digest(shape)


def normalize_type_paths(unit, root, directory, build_root, arguments):
    # Clang embeds the include spelling in anonymous type names. The same
    # declaration reached as ../include/model.h and /source/include/model.h
    # must not become incompatible layouts. Normalize at merge time so cached
    # AST results remain usable, using only files actually read by this TU.
    paths = {}
    included = {}
    search_paths = []

    # These are resolved absolute paths. Path.is_relative_to walks every parent
    # in Python 3.14; doing that for each include/search-directory pair dominates
    # cached kernel runs. Match a complete directory prefix instead.
    def prefix(path):
        value = str(path).rstrip(os.sep) + os.sep
        return value, os.path.normcase(value)

    root_prefix, root_match = prefix(root)
    build_prefix, build_match = prefix(build_root) if build_root else (None, None)
    options = iter(arguments)
    for option in options:
        if option in ("-I", "-isystem", "-iquote"):
            spelling = next(options, None)
        elif option.startswith("-I"):
            spelling = option[2:]
        else:
            continue
        if spelling:
            base, match = prefix((directory / spelling).resolve())
            search_paths.append((spelling, base, match))
    for name in unit["includes"]:
        normalized = os.path.normcase(name)
        if normalized.startswith(root_match):
            relative = name[len(root_prefix) :].replace(os.sep, "/")
        elif build_match and normalized.startswith(build_match):
            relative = "@build/" + name[len(build_prefix) :].replace(os.sep, "/")
        else:
            continue
        path = Path(name)
        included[path] = relative
        from_directory = os.path.relpath(path, directory)
        spellings = [relative, str(path), from_directory]
        for spelling_prefix, base, match in search_paths:
            if normalized.startswith(match):
                spelling = (
                    spelling_prefix.rstrip("/")
                    + "/"
                    + name[len(base) :].replace(os.sep, "/")
                )
                spellings.append(spelling)
        for spelling in spellings:
            paths.setdefault(spelling, set()).add(relative)

    def replace(match):
        spelling = match[2]
        if spelling not in paths:
            # Out-of-tree builds also reach source headers through symlinks
            # such as build/src. Only accept paths this TU actually included.
            paths[spelling] = {
                included[path]
                for base in (directory, root)
                if (path := (base / spelling).resolve()) in included
            }
        candidates = paths[spelling]
        if len(candidates) == 1:
            return match[1] + next(iter(candidates)) + match[3]
        return match[0]

    def normalize(text):
        if "(anonymous at " not in text and "(unnamed at " not in text:
            return text
        return re.sub(r"(\((?:anonymous|unnamed) at )(.+?)(:\d+:\d+\))", replace, text)

    for record in unit["records"]:
        for key in ("name", "tag"):
            record[key] = normalize(record[key])
        for field in record["fields"]:
            for key in ("type", "canonicalType"):
                field[key] = normalize(field[key])


class BuildRecords:
    def __init__(self):
        self.records = {}
        self.by_usr = {}
        self.targets = {}
        self.references = {}
        self.forward_origins = {}
        self.forward_bindings = {}
        self.layout_keys = {}

    def key(self, record):
        # Shared headers recur in thousands of TUs. Keep the persisted digest
        # unchanged, but only serialize/hash each distinct layout once.
        signature = (
            record["id"],
            record["kind"],
            record["size"],
            record["align"],
            tuple(sorted(record["location"].items())),
            record.get("incomplete", False),
            tuple(
                (
                    f["name"],
                    layout_type_spelling(f["canonicalType"]),
                    f["offsetBits"],
                    f["sizeBits"],
                    f["bitfield"],
                )
                for f in record["fields"]
            ),
            tuple((v["name"], v["value"]) for v in record["values"])
            if "values" in record
            else None,
        )
        if signature not in self.layout_keys:
            self.layout_keys[signature] = record_key(record)
        return self.layout_keys[signature]

    def add(self, unit):
        local = {r["id"]: self.key(r) for r in unit["records"]}
        for origin, target in unit["forwardBindings"].items():
            if target in local:
                self.forward_bindings.setdefault(origin, set()).add(local[target])
        for record in unit["records"]:
            key = local[record["id"]]
            if record.get("incomplete"):
                self.forward_origins.setdefault(key, set()).update(
                    unit["forwardOrigins"].get(record["id"], ())
                )
            self.by_usr.setdefault(record["id"], set()).add(key)
            if key not in self.records:
                self.records[key] = record
            else:
                self.records[key]["aliases"] = sorted(
                    set(self.records[key]["aliases"]) | set(record["aliases"])
                )
            for index, field in enumerate(record["fields"]):
                field_key = (key, index)
                if field["target"] in local:
                    target = field["target"]
                    self.targets.setdefault(field_key, set()).add(local[target])
                references = self.references.setdefault(field_key, {})
                for ref in unit["references"].get(field["id"], []):
                    references[(ref["file"], ref["line"], ref["column"])] = ref

    def materialize(self):
        redirects = {}
        for key, origins in self.forward_origins.items():
            targets = {
                target
                for origin in origins
                for target in self.forward_bindings.get(origin, ())
            }
            if targets:
                redirects[key] = targets
                stub = self.records.pop(key)
                self.by_usr[stub["id"]].discard(key)
                self.by_usr[stub["id"]].update(targets)
                for target in targets:
                    self.records[target]["aliases"] = sorted(
                        set(self.records[target]["aliases"]) | set(stub["aliases"])
                    )
        ids = {
            key: record["id"]
            if len(self.by_usr[record["id"]]) == 1
            else f"{record['id']}@variant:{key[:20]}"
            for key, record in self.records.items()
        }
        references = {}
        for key, record in self.records.items():
            old_id = record["id"]
            record["id"] = ids[key]
            for index, field in enumerate(record["fields"]):
                field_key = (key, index)
                if ids[key] != old_id:
                    field["id"] = f"{ids[key]}@field:{index}"
                targets = set()
                candidates = self.targets.get(field_key, ())
                targets.update(
                    resolved
                    for value in candidates
                    for resolved in redirects.get(value, {value})
                )
                # A USR alone does not prove ownership: an external SDK may
                # declare the same C tag as an unrelated project header.
                # Complete owned forward declarations only through origins
                # observed in a TU, never through a global name fallback.
                field["target"] = (
                    ids[next(iter(targets))] if len(targets) == 1 else None
                )
                if len(targets) > 1:
                    field["targetVariants"] = sorted(ids[t] for t in targets)
                refs = self.references.get(field_key)
                if refs:
                    references[field["id"]] = sorted(
                        refs.values(), key=lambda r: (r["file"], r["line"], r["column"])
                    )
        records = sorted(
            self.records.values(), key=lambda r: (r["anonymous"], r["name"], r["id"])
        )
        fields = [f["id"] for r in records for f in r["fields"]]
        if len(fields) != len(set(fields)):
            raise ValueError("Build analysis produced duplicate field identities")
        return records, references


class HeaderContexts:
    def __init__(self, commands, sources=None):
        commands = tuple(commands)
        self.prelude = next((c for c in commands if c.contents is not None), None)
        self.parents = {}
        self.stems = {}
        sources = sources or {}
        # Index the existing ordering once: matching stem, longest shared
        # directory, then native input filename. A unity command contributes
        # the original source paths it actually included as well as its input.
        for command in sorted(commands, key=lambda c: c.file.as_posix()):
            for file in sources.get(id(command), (command.file,)):
                stem = self.stems.setdefault(file.stem, {})
                for parent in file.parents:
                    self.parents.setdefault(parent, command)
                    stem.setdefault(parent, command)

    def closest(self, header):
        candidates = self.stems.get(header.stem, self.parents)
        return next(
            candidates[parent] for parent in header.parents if parent in candidates
        )


def header_commands(header, contexts, config):
    context = contexts.closest(header)
    cpp = (
        "++" in context.compiler
        or context.file.suffix in (".cc", ".cpp", ".cxx", ".C")
        or any("++" in arg for arg in context.arguments if arg.startswith("-std="))
    )
    language = "c++" if cpp else "c"
    for i, arg in enumerate(context.arguments):
        if arg == "-x" and i + 1 < len(context.arguments):
            language = context.arguments[i + 1]
        elif arg.startswith("-x") and len(arg) > 2:
            language = arg[2:]
    prelude = contexts.prelude
    if prelude is None and config.headers:
        prelude = CompileCommand(
            config.source / ".struct-explorer-headers.c",
            context.directory,
            (*context.arguments, "-x", language),
            context.compiler,
            "".join(f'#include "{p.as_posix()}"\n' for p in config.headers),
        )
    primary = (
        CompileCommand(
            prelude.file,
            prelude.directory,
            prelude.arguments,
            prelude.compiler,
            prelude.contents,
            (header.as_posix(),),
        )
        if prelude
        else CompileCommand(
            header,
            context.directory,
            (*context.arguments, "-x", language),
            context.compiler,
        )
    )
    contextual = CompileCommand(
        context.file,
        context.directory,
        context.arguments,
        context.compiler,
        context.contents,
        (header.as_posix(),),
    )
    return primary, contextual


def parse_header(request):
    task, contextual = request
    command, result = task.command, parse_command(task)
    if result["errors"]:
        # Private headers may require declarations from their includer.
        contextual_result = parse_command(replace(task, command=contextual))
        if not contextual_result["errors"]:
            command, result = contextual, contextual_result
    return command, result


def analyze_build(config, progress=None):
    from .declarations import compiler_args, compiler_version, resource_directory

    if config.compilation_database:
        default_arguments = ["-fparse-all-comments", *config.clang_args]
        commands, excluded = read_commands(
            config.compilation_database,
            config.source,
            config.clang_args,
            resource_directory(),
        )
    else:
        default_arguments = compiler_args(config)
        arguments = tuple(default_arguments)
        files = set(config.translation_units) | set(config.reference_files)
        for pattern in config.translation_unit_globs:
            files.update(
                p.resolve() for p in config.source.glob(pattern) if p.is_file()
            )
        commands = [
            CompileCommand(p, config.source, arguments, "clang") for p in sorted(files)
        ]
        excluded = []
        if config.headers or not commands:
            commands.insert(
                0,
                CompileCommand(
                    config.source / ".struct-explorer-headers.c",
                    config.source,
                    arguments,
                    "clang",
                    "".join(f'#include "{p.as_posix()}"\n' for p in config.headers),
                ),
            )
    build_root = (
        config.compilation_database.parent
        if config.compilation_database
        and not config.compilation_database.parent.is_relative_to(config.source)
        else None
    )
    owned = []
    for command in commands:
        relative = relative_file(command.file, config.source, build_root)
        if command.contents is not None or belongs_to_project(relative, config):
            owned.append(command)
        else:
            excluded.append({"file": relative, "reason": "outside project scope"})
    commands = owned
    if not commands:
        raise ValueError("No compilation commands match the project source scope")
    version = compiler_version()
    parser_version = digest([version, PARSER_SCHEMA])

    def parse_task(command, references):
        return ParseTask(
            config.source,
            command,
            references,
            config.cache_dir,
            parser_version,
            build_root,
        )

    tasks = [
        parse_task(
            c,
            c.contents is None
            and config.analyze_references
            and matches(
                relative_file(c.file, config.source, build_root), config.reference_globs
            ),
        )
        for c in commands
    ]
    merged = BuildRecords()
    skipped = []
    targets = set()
    included = set()
    context_sources = {}
    reference_coverage = {"parsed": 0, "total": 0, "skipped": []}
    if config.jobs == 1:
        results = map(parse_command, tasks)
        executor = None
    else:
        executor = ProcessPoolExecutor(
            max_workers=config.jobs,
            mp_context=multiprocessing.get_context("spawn"),
            max_tasks_per_child=20,
        )
        results = executor.map(
            parse_command, tasks, chunksize=1, buffersize=config.jobs * 2
        )
    try:
        for index, result in enumerate(results):
            if tasks[index].references:
                reference_coverage["total"] += 1
                if result["errors"]:
                    reference_coverage["skipped"].append(
                        {"file": result["file"], "errors": result["errors"]}
                    )
                else:
                    reference_coverage["parsed"] += 1
            if result["errors"]:
                skipped.append({"file": result["file"], "errors": result["errors"]})
                if progress:
                    progress(
                        f"{config.dataset_id}: failed {result['file']}: {result['errors'][0]}"
                    )
            else:
                normalize_type_paths(
                    result,
                    config.source,
                    commands[index].directory,
                    build_root,
                    commands[index].arguments,
                )
                merged.add(result)
                targets.add(result["target"])
                included.update(result["includes"])
                command = commands[index]
                fragments = tuple(
                    path
                    for name in result["includes"]
                    if name.endswith(
                        (".c", ".cc", ".cpp", ".cxx", ".c++", ".C", ".m", ".mm")
                    )
                    and (path := Path(name)) != command.file
                    and path.is_relative_to(config.source)
                )
                if fragments:
                    # Identity keys avoid hashing long compiler-argument tuples
                    # for every candidate context of every unused header.
                    context_sources[id(command)] = (command.file, *fragments)
            if progress and ((index + 1) % 20 == 0 or index + 1 == len(commands)):
                progress(
                    f"{config.dataset_id}: build commands {index + 1}/{len(commands)}, failed {len(skipped)}"
                )
    finally:
        if executor:
            executor.shutdown()
    if not config.compilation_database:
        # Some projects include implementation fragments such as free.c from
        # their owning translation unit. Its successful AST already covers them.
        fragments = {
            item["file"]
            for item in skipped
            if str(config.source / item["file"]) in included
        }
        skipped = [item for item in skipped if item["file"] not in fragments]
        reference_fragments = [
            item for item in reference_coverage["skipped"] if item["file"] in fragments
        ]
        reference_coverage["total"] -= len(reference_fragments)
        reference_coverage["skipped"] = [
            item
            for item in reference_coverage["skipped"]
            if item["file"] not in fragments
        ]
        excluded.extend(
            {"file": file, "reason": "included implementation fragment"}
            for file in sorted(fragments)
        )
        commands = [
            command
            for command in commands
            if command.file.relative_to(config.source).as_posix() not in fragments
        ]
    # Headers not reached by the selected source files still contain public and
    # private project types. Parse them under the profile or nearest TU context.
    headers = set(config.headers) | {
        p.resolve()
        for pattern in config.header_globs
        for p in config.source.glob(pattern)
        if p.is_file()
        and p.resolve().is_relative_to(config.source)
        and belongs_to_project(
            p.resolve().relative_to(config.source).as_posix(), config
        )
    }
    header_count = 0
    contexts = HeaderContexts(commands, context_sources)
    requests = []
    for header in sorted(headers):
        if str(header) in included:
            continue
        command, contextual = header_commands(header, contexts, config)
        requests.append((header, (parse_task(command, False), contextual)))
    executor = None
    if config.jobs == 1 or not requests:
        results = (
            (header, parse_header(request))
            for header, request in requests
            if str(header) not in included
        )
    else:
        executor = ProcessPoolExecutor(
            max_workers=config.jobs,
            mp_context=multiprocessing.get_context("spawn"),
            max_tasks_per_child=20,
        )
        results = zip(
            (header for header, _ in requests),
            executor.map(
                parse_header,
                (request for _, request in requests),
                chunksize=1,
                buffersize=config.jobs * 2,
            ),
            strict=True,
        )
    try:
        for header, (command, result) in results:
            # Merge in the same order as serial analysis. An earlier header
            # may include this one under required macros: ignore a speculative
            # standalone result rather than introducing a different layout.
            if str(header) in included:
                continue
            header_count += 1
            commands.append(command)
            if result["errors"]:
                skipped.append(
                    {
                        "file": header.relative_to(config.source).as_posix(),
                        "errors": result["errors"],
                    }
                )
                if progress:
                    progress(
                        f"{config.dataset_id}: failed header {header.relative_to(config.source)}: {result['errors'][0]}"
                    )
            else:
                normalize_type_paths(
                    result,
                    config.source,
                    command.directory,
                    build_root,
                    command.arguments,
                )
                merged.add(result)
                targets.add(result["target"])
                included.update(result["includes"])
            if progress:
                progress(
                    f"{config.dataset_id}: header {header.relative_to(config.source)}, failed {len(skipped)}"
                )
    finally:
        if executor:
            executor.shutdown()
    external = [
        {"file": e["file"], "errors": [e["reason"]]}
        for e in excluded
        if e["reason"] == "outside source directory"
    ]
    skipped.extend(external)
    coverage = {
        "mode": "compilation-database"
        if config.compilation_database
        else "source-files",
        "complete": not skipped,
        "parsed": len(commands) + len(external) - len(skipped),
        "total": len(commands) + len(external),
        "skipped": skipped,
        "excluded": excluded,
        "headers": {"total": len(headers), "supplemental": header_count},
        "references": reference_coverage,
    }
    if skipped and not config.allow_partial:
        raise BuildAnalysisError(coverage)
    records, references = merged.materialize()
    records, references, source_files = select_records(records, references, config)
    sources = {}
    for relative in sorted(source_files):
        base = build_root if relative.startswith("@build/") else config.source
        if base is None:
            raise ValueError(f"No build directory for generated source: {relative}")
        file = (base / relative.removeprefix("@build/")).resolve()
        if not file.is_relative_to(base):
            raise ValueError(
                f"Cached source is outside the source directory: {relative}"
            )
        sources[relative] = file.read_text(errors="replace").splitlines()
    command_data = [
        {
            "file": relative_file(c.file, config.source, build_root),
            "directory": display_path(str(c.directory), config.source, build_root),
            "compiler": display_path(c.compiler, config.source, build_root),
            "arguments": [
                display_path(a, config.source, build_root) for a in c.arguments
            ],
            **(
                {
                    "includeAfter": [
                        display_path(p, config.source, build_root)
                        for p in c.include_after
                    ]
                }
                if c.include_after
                else {}
            ),
            **(
                {"contents": display_path(c.contents, config.source, build_root)}
                if c.contents is not None
                else {}
            ),
        }
        for c in commands
    ]
    return Analysis(
        records=records,
        references=references,
        sources=sources,
        target=", ".join(sorted(targets)),
        arguments=default_arguments,
        reference_coverage=coverage["references"],
        build=BuildReport(coverage, command_data),
    )
