"""Choose display metadata from the definition, not unrelated redeclarations."""

import bisect
import re

SOURCE_TRIVIA = re.compile(
    # Consume preprocessing numbers before character literals: C++ digit
    # separators must not hide the declarations between two apostrophes.
    r"\b[0-9](?:[\w.']|(?<=[eEpP])[+-])*"
    r'|R"(?P<delimiter>[^\s()\\]{0,16})\(.*?\)(?P=delimiter)"'
    r'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    r"|//[^\n]*|/\*.*?\*/",
    re.S,
)


def read_lines(path, encoding=None, errors="replace"):
    """Lines as Clang numbers them. str.splitlines() also breaks at form feeds."""
    # Text mode has already turned CRLF and lone CR, which Clang counts, into LF.
    lines = path.read_text(encoding=encoding, errors=errors).split("\n")
    if not lines[-1]:
        lines.pop()
    return lines


def clean_comment(raw):
    if not raw:
        return ""
    raw = re.sub(
        r"/\*+!?<?(.*?)\*/|//[/!]?<?([^\n]*)",
        lambda match: match[1] if match[1] is not None else match[2],
        raw,
        flags=re.S,
    )
    raw = re.sub(r"(?m)^\s*\*\s?", "", raw)
    raw = re.sub(r"[@\\](?:struct|file|union)\s+\S+", "", raw)
    raw = re.sub(r"[@\\](?:brief|details|note|a|p|c)\b\s*", "", raw)
    return re.sub(r"\n{3,}", "\n\n", raw).strip()


class DefinitionSource:
    def __init__(self, lines):
        self.text = "\n".join(lines)
        self.starts = [0]
        self.starts.extend(m.end() for m in re.finditer("\n", self.text))
        self.comments = []

        def hide(match):
            if match[0].startswith(("//", "/*")):
                start, end = match.span()
                if self.comments:
                    previous = self.comments[-1]
                    gap = self.text[previous[1] : start]
                    if not gap.strip() and gap.count("\n") <= 1:
                        start = previous[0]
                        self.comments.pop()
                self.comments.append((start, end))
            return re.sub(r"[^\n]", " ", match[0])

        self.code = SOURCE_TRIVIA.sub(hide, self.text)
        self.comment_starts = [start for start, _ in self.comments]
        self.comment_ends = [end for _, end in self.comments]
        self.boundaries = [m.start() for m in re.finditer(r"[;{}#]", self.code)]
        self.closing = {}
        stack = []
        for match in re.finditer(r"[{}]", self.code):
            if match[0] == "{":
                stack.append(match.start())
            elif stack:
                self.closing[stack.pop()] = match.start()
        self.definitions = {}

    def definition(self, record):
        location = record["location"]
        key = (record["kind"], record["tag"], location["line"], location["endLine"])
        if key not in self.definitions:
            self.definitions[key] = self._definition(*key)
        return self.definitions[key]

    def _definition(self, kind, tag, line, end_line):
        if not tag or not 0 < line <= end_line <= len(self.starts):
            return None
        start = self.starts[line - 1]
        end = self.starts[line] if line < len(self.starts) else len(self.code)
        boundary = bisect.bisect_left(self.boundaries, start) - 1
        prefix_start = self.boundaries[boundary] + 1 if boundary >= 0 else 0
        keyword = "(?:struct|class)" if kind in ("struct", "class") else kind
        if kind == "enum":
            keyword += r"(?:\s+(?:class|struct))?"
        pattern = (
            rf"\b{keyword}\s+"
            r"(?:(?:[A-Z_]\w*|__attribute__|__declspec)(?:\([^;{}]*?\))?\s+)*?"
            + re.escape(tag)
            + r"\b"
        )
        # A declaration macro may supply only the keyword/attributes while the
        # named record's complete body remains at the call site.
        pattern = rf"(?:{pattern}|\b\w+\s*\(\s*{re.escape(tag)}\s*\)(?=\s*\{{))"
        definitions = []
        for match in re.finditer(pattern, self.code[prefix_start:end]):
            declaration = prefix_start + match.start()
            after_name = prefix_start + match.end()
            opening = self.code.find("{", after_name)
            closing = self.closing.get(opening)
            semicolon = self.code.find(";", after_name)
            if (
                closing is None
                or 0 <= semicolon < opening
                or bisect.bisect_right(self.starts, closing) != end_line
            ):
                continue
            # The name and matching brace must address this actual definition.
            # Ambiguous macro/conditional source spellings retain Clang metadata.
            if bisect.bisect_right(self.starts, after_name - 1) != line:
                continue
            previous = bisect.bisect_left(self.boundaries, declaration) - 1
            prefix = self.code[
                (self.boundaries[previous] + 1 if previous >= 0 else 0) : declaration
            ]
            terminator = self.code.find(";", closing)
            tail = self.code[closing + 1 : terminator] if terminator >= 0 else ""
            aliases = (
                re.findall(r"\b[A-Za-z_]\w*\b", tail)
                if re.search(r"\btypedef\b", prefix)
                else []
            )
            if not aliases and terminator >= 0:
                following = re.match(
                    rf"\s*typedef\s+(?:struct|union|enum|class)\s+{re.escape(tag)}\s+(\w+)\s*;",
                    self.code[terminator + 1 :],
                )
                if following:
                    aliases = [following[1]]
            comment = ""
            index = bisect.bisect_right(self.comment_ends, declaration) - 1
            if index >= 0:
                begin, finish = self.comments[index]
                line_start = self.text.rfind("\n", 0, begin) + 1
                if not self.code[line_start:begin].strip() and not re.search(
                    r"[;{}#]", self.code[finish:declaration]
                ):
                    comment = clean_comment(self.text[begin:finish])
            definitions.append((aliases, comment, declaration, closing, terminator))
        return definitions[0] if len(definitions) == 1 else None


def normalize_metadata(records, sources):
    """Refresh metadata for fresh and cached output without changing type identity."""
    parsed = {}
    changed = set()

    def source_for(file):
        if file not in parsed:
            parsed[file] = DefinitionSource(sources[file])
        return parsed[file]

    for record in records:
        for field in record["fields"]:
            location = field["location"]
            if location["endLine"] < location["line"]:
                # CIndex can end an implicit lambda capture's extent at the
                # captured variable's earlier declaration. Its own source point
                # is the capture site, not that reversed range.
                location["endLine"] = location["line"]
                changed.add(record["id"])
        if record.get("incomplete") or not record["tag"]:
            continue
        templated = ">" in record["id"] or "@template:" in record["id"]
        if not record["comment"] and (record["name"] == record["tag"] or templated):
            continue
        file = record["location"]["file"]
        source = source_for(file)
        definition = source.definition(record)
        if definition is None:
            continue
        aliases, comment, declaration, closing, terminator = definition
        old_name, old_comment = record["name"], record["comment"]
        # Template instantiations need their argument spelling, which cannot be
        # reconstructed from the primary definition's source alone.
        if not templated:
            primary = [name for name in aliases if name in record["aliases"]]
            # An inline typedef is part of the definition. Later aliases (even
            # explicit cleanup helpers) must not replace the declared type name.
            # All aliases remain available for lookup.
            if old_name not in primary:
                record["name"] = next(iter(primary), record["tag"])
        if not old_comment:
            comment = ""
        elif not comment:
            # Preserve a real trailing comment when Clang attached it here.
            start = bisect.bisect_left(source.comment_starts, closing)
            for begin, finish in source.comments[start:]:
                if "\n" in source.text[closing:begin]:
                    break
                if (
                    terminator < begin
                    and clean_comment(source.text[begin:finish]) == old_comment
                ):
                    comment = old_comment
                    break
        record["comment"] = comment
        if (old_name, old_comment) != (record["name"], comment):
            changed.add(record["id"])
    if changed:
        records.sort(key=lambda r: (r["anonymous"], r["name"], r["id"]))
    return sorted(changed)
