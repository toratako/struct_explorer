"""Clang extraction of declarations, layouts and direct field references."""

import hashlib
import re
import shutil
import subprocess
from collections import defaultdict
from ctypes import POINTER, byref, c_int, c_size_t, c_uint, c_void_p, cast
from pathlib import Path

from .ast_walk import NativeWalk
from .source_metadata import clean_comment

try:
    from clang import cindex as cx
except ImportError as error:
    raise RuntimeError(
        "Install requirements.txt, or use a Python with clang bindings (e.g. /usr/bin/python3)."
    ) from error


# Recent bindings guard every cursor property with a native cursor comparison.
# Cursor equality first compares kind, and the null cursor is InvalidFile.
# Keep the native check for that kind; ordinary AST cursors need no FFI call.
def _fast_null_guard(original):
    null_kind = cx.CursorKind.INVALID_FILE.value

    def is_null(cursor):
        return cursor._kind_id == null_kind and original(cursor)

    return is_null


if hasattr(cx.Cursor, "is_null"):
    cx.Cursor.is_null = _fast_null_guard(cx.Cursor.is_null)

RECORDS = {
    cx.CursorKind.STRUCT_DECL,
    cx.CursorKind.UNION_DECL,
    cx.CursorKind.ENUM_DECL,
    cx.CursorKind.CLASS_DECL,
    cx.CursorKind.CLASS_TEMPLATE,
    cx.CursorKind.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION,
}
FUNCTIONS = {
    cx.CursorKind.FUNCTION_DECL,
    cx.CursorKind.CXX_METHOD,
    cx.CursorKind.CONSTRUCTOR,
    cx.CursorKind.DESTRUCTOR,
    cx.CursorKind.FUNCTION_TEMPLATE,
}
TEMPLATES = {
    cx.CursorKind.CLASS_TEMPLATE,
    cx.CursorKind.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION,
}
TYPEDEFS = {cx.CursorKind.TYPEDEF_DECL, cx.CursorKind.TYPE_ALIAS_DECL}
LITERALS = {
    cx.CursorKind.INTEGER_LITERAL,
    cx.CursorKind.FLOATING_LITERAL,
    cx.CursorKind.IMAGINARY_LITERAL,
    cx.CursorKind.STRING_LITERAL,
    cx.CursorKind.CHARACTER_LITERAL,
    cx.CursorKind.CXX_BOOL_LITERAL_EXPR,
    cx.CursorKind.CXX_NULL_PTR_LITERAL_EXPR,
}
ARRAYS = {
    cx.TypeKind.CONSTANTARRAY,
    cx.TypeKind.INCOMPLETEARRAY,
    cx.TypeKind.VARIABLEARRAY,
}
POINTERS = {
    cx.TypeKind.POINTER,
    cx.TypeKind.LVALUEREFERENCE,
    cx.TypeKind.RVALUEREFERENCE,
}
COLLECTION_KINDS = (
    RECORDS
    | TYPEDEFS
    | FUNCTIONS
    | {
        cx.CursorKind.FIELD_DECL,
        cx.CursorKind.VAR_DECL,
        cx.CursorKind.PARM_DECL,
        cx.CursorKind.CXX_BASE_SPECIFIER,
        cx.CursorKind.TYPE_REF,
        cx.CursorKind.LAMBDA_EXPR,
    }
)
COLLECTION_KIND_IDS = {kind.value for kind in COLLECTION_KINDS}
REFERENCE_KIND_IDS = {
    kind.value for kind in FUNCTIONS | {cx.CursorKind.MEMBER_REF_EXPR}
}
LITERAL_KIND_IDS = {kind.value for kind in LITERALS}


def cursor_file(cursor):
    """Read the file for scope checks without decoding unused coordinates."""
    location = cursor.location
    if location._data is not None:
        return location._data[0]
    file = cx.c_object_p()
    cx.conf.lib.clang_getInstantiationLocation(location, byref(file), None, None, None)
    return cx.File(file) if file else None


def anonymous_record(cursor):
    predicate = cx.conf.lib.clang_Cursor_isAnonymousRecordDecl
    predicate.argtypes = [cx.Cursor]
    predicate.restype = c_uint
    return bool(predicate(cursor))


def member_declaration(cursor):
    if cursor.kind == cx.CursorKind.FIELD_DECL:
        declaration = cursor.type.get_declaration()
        if anonymous_record(declaration):
            return declaration.canonical
    return cursor.canonical


def nullable(value):
    return value if value >= 0 else None


def _padding(fields, size):
    padding = []
    end = 0
    for f in fields:
        if f["offsetBits"] is None or f["sizeBits"] is None:
            end = None
            break
        if f["offsetBits"] > end:
            padding.append({"offsetBits": end, "sizeBits": f["offsetBits"] - end})
        end = max(end, f["offsetBits"] + f["sizeBits"])
    if end is not None and end < size * 8:
        padding.append({"offsetBits": end, "sizeBits": size * 8 - end})
    return padding


class Extractor:
    def __init__(self, root, *, unresolved_targets=False, build_root=None):
        self.root = Path(root).resolve()
        self.build_root = Path(build_root).resolve() if build_root else None
        self.index = cx.Index.create()
        self.sources = {}
        self.aliases = defaultdict(list)
        self.records = {}
        self.cursors = {}
        self.definitions = defaultdict(dict)
        self.typedefs = []
        self.type_aliases = {}
        self.template_fields = {}
        self.template_token_prefixes = {}
        self.capture_types = {}
        self.anonymous_siblings = {}
        self.field_ordinals = {}
        self.usrs = {}
        self.field_ids = set()
        self.refs = defaultdict(dict)
        self.unresolved_targets = unresolved_targets
        self.pointer_sizes = {}
        self.alias_targets = {}
        self.forward_declarations = defaultdict(dict)
        self.forward_origins = {}
        self.forward_bindings = {}
        self.relative_paths = {}
        self.file_handles = {}
        self.native_walk = None

    def relative(self, file):
        if not file:
            return None
        handle = cast(file.obj, c_void_p).value if isinstance(file, cx.File) else None
        if handle is not None and handle in self.file_handles:
            return self.file_handles[handle]
        name = str(file)
        if name.startswith("<"):
            return None
        if name not in self.relative_paths:
            self.relative_paths[name] = self._relative_path(Path(name).resolve())
        path = self.relative_paths[name]
        if handle is not None:
            self.file_handles[handle] = path
        return path

    def _relative_path(self, file):
        try:
            return file.relative_to(self.root).as_posix()
        except ValueError:
            if self.build_root:
                try:
                    return "@build/" + file.relative_to(self.build_root).as_posix()
                except ValueError:
                    pass
            return None

    def source(self, file):
        path = self.relative(file)
        if path and path not in self.sources:
            base = self.build_root if path.startswith("@build/") else self.root
            relative = (
                path.removeprefix("@build/") if path.startswith("@build/") else path
            )
            self.sources[path] = (
                (base / relative).read_text(errors="replace").splitlines()
            )
        return path

    def stable(self, usr):
        if self.build_root:
            usr = usr.replace(str(self.build_root), "/@build")
        return usr.replace(str(self.root), "")

    def type_spelling(self, text):
        text = text.replace(" at " + str(self.root) + "/", " at ")
        return (
            text.replace(" at " + str(self.build_root) + "/", " at @build/")
            if self.build_root
            else text
        )

    def usr(self, cursor):
        if cursor in self.usrs:
            return self.usrs[cursor]
        usr = cursor.get_usr()
        if not usr:
            usr = f"{self.relative(cursor.location.file)}:{cursor.location.line}:{cursor.location.column}:{cursor.kind.name}"
            discriminator = self.template_fallback_identity(cursor)
            if discriminator:
                usr += "@template:" + discriminator
        if cursor.kind in RECORDS and cursor.semantic_parent.kind in RECORDS:
            parent = cursor.semantic_parent
            usr = self.usr(parent) + usr.removeprefix(parent.get_usr())
        if cursor.kind in RECORDS and re.search(r"\bnoexcept\b", cursor.type.spelling):
            # CIndex omits exception specifications from function template
            # arguments, including partial specializations expanded together.
            spelling = self.type_spelling(cursor.type.get_canonical().spelling)
            usr += "@exception-spec:" + hashlib.sha256(spelling.encode()).hexdigest()
        if (" " in usr or re.search(r"@Sa(?=$|[@#])", usr)) and cursor.kind in (
            cx.CursorKind.STRUCT_DECL,
            cx.CursorKind.CLASS_DECL,
        ):
            discriminator = self.template_argument_identity(cursor)
            if discriminator:
                marker = (
                    "@lambda-template:"
                    if "(lambda at " in cursor.type.spelling
                    else "@member-pointer:"
                )
                usr += marker + discriminator
        if cursor.kind in RECORDS and (
            cursor.is_anonymous() or cursor.semantic_parent.kind in FUNCTIONS
        ):
            # Clang gives anonymous siblings expanded from one macro the same
            # USR and source position. Their declaration order distinguishes them.
            parent = cursor.semantic_parent
            if parent not in self.anonymous_siblings:
                groups = defaultdict(list)

                pending = list(reversed(list(parent.get_children())))
                while pending:
                    child = pending.pop()
                    if child.kind in RECORDS:
                        if child.semantic_parent == parent and child.is_definition():
                            groups[child.get_usr()].append(child)
                    elif parent.kind in FUNCTIONS and child.kind not in FUNCTIONS:
                        pending.extend(reversed(list(child.get_children())))
                ordinals = {}
                for key, group in groups.items():
                    if len(group) < 2:
                        continue
                    distinct = parent.kind not in FUNCTIONS
                    if not distinct:
                        signature = self.definition_signature(group[0])
                        distinct = any(
                            self.definition_signature(c) != signature for c in group[1:]
                        )
                    if distinct:
                        positions = {}
                        for index, declaration in enumerate(group):
                            positions.setdefault(declaration, index)
                        ordinals[key] = positions
                self.anonymous_siblings[parent] = ordinals
            positions = self.anonymous_siblings[parent].get(cursor.get_usr(), {})
            if positions:
                definition = (
                    cursor if cursor.is_definition() else cursor.get_definition()
                )
                if definition in positions:
                    usr += f"@anonymous{positions[definition]}"
        self.usrs[cursor] = self.stable(usr)
        return self.usrs[cursor]

    def template_spelling(self, type_):
        spelling = re.sub(
            r" at ([^()]+?):(\d+):(\d+)",
            lambda m: " at " + (self.relative(m[1]) or m[1]) + ":" + m[2] + ":" + m[3],
            type_.get_canonical().spelling,
        )
        return self.type_spelling(spelling)

    def template_fallback_identity(self, cursor):
        # CIndex returns an empty USR for class-valued C++20 template arguments.
        # The declaration location alone cannot distinguish their instantiations.
        if cursor.kind in RECORDS and cursor.type.get_num_template_arguments() >= 0:
            return hashlib.sha256(
                self.template_spelling(cursor.type).encode()
            ).hexdigest()
        return None

    def template_argument_identity(self, cursor):
        """Disambiguate member-pointer and lambda arguments omitted by CIndex."""
        type_ = cursor.type.get_canonical()
        count = type_.get_num_template_arguments()
        spelling = type_.spelling
        if count < 0 or ("::*" not in spelling and "(lambda at " not in spelling):
            return None
        # Resolve anonymous type locations before hashing so relative includes
        # and a relocated checkout do not change the identity.
        parts = [self.template_spelling(type_)]
        pending = [type_.get_template_argument_type(i) for i in range(count)]
        seen = set()
        while pending:
            argument = pending.pop().get_canonical()
            key = (argument.kind, argument.spelling)
            if key in seen:
                continue
            seen.add(key)
            if argument.kind == cx.TypeKind.MEMBERPOINTER:
                owner = argument.get_class_type().get_declaration()
                if owner and owner != cursor:
                    parts.append(self.usr(owner))
                pending.append(argument.get_pointee())
            elif argument.kind in POINTERS:
                pending.append(argument.get_pointee())
            elif argument.kind in ARRAYS:
                pending.append(argument.element_type)
            elif argument.kind == cx.TypeKind.FUNCTIONPROTO:
                pending.extend([argument.get_result(), *argument.argument_types()])
            else:
                declaration = argument.get_declaration()
                if declaration and declaration.kind in RECORDS:
                    parts.append(self.stable(declaration.get_usr()))
                pending.extend(
                    argument.get_template_argument_type(i)
                    for i in range(argument.get_num_template_arguments())
                )
        return hashlib.sha256("\0".join(parts).encode()).hexdigest()

    def declaration_location(self, cursor):
        return (
            self.relative(cursor.location.file),
            cursor.location.line,
            cursor.location.column,
        )

    def identity(self, cursor):
        usr = self.usr(cursor)
        if cursor.kind in RECORDS:
            definitions = self.definitions.get(usr, {})
            if len(definitions) > 1:
                location = self.declaration_location(cursor)
                if location in definitions:
                    return f"{usr}@{location[0]}:{location[1]}:{location[2]}"
                # An opaque declaration with multiple possible definitions must
                # not acquire an arbitrary target from another translation unit.
        elif cursor.kind == cx.CursorKind.FIELD_DECL:
            parent = cursor.semantic_parent
            parent_usr = self.stable(parent.get_usr())
            parent_id = self.identity(parent)
            if not cursor.get_usr():
                # Implicit fields for anonymous records can share the same
                # macro expansion position, even within one parent.
                if parent not in self.field_ordinals:
                    self.field_ordinals[parent] = {
                        member_declaration(field): i
                        for i, field in enumerate(self.members(parent))
                    }
                return f"{parent_id}@FI@anonymous{self.field_ordinals[parent][member_declaration(cursor)]}"
            if parent_id != parent_usr:
                return parent_id + usr.removeprefix(parent_usr)
        return usr

    def definition_signature(self, cursor):
        members = []
        if cursor.kind == cx.CursorKind.ENUM_DECL:
            members = [
                (child.spelling, child.enum_value)
                for child in cursor.get_children()
                if child.kind == cx.CursorKind.ENUM_CONSTANT_DECL
            ]
        else:
            for child in self.fields(cursor):
                members.append(
                    (
                        child.spelling,
                        child.type.get_canonical().spelling,
                        child.type.get_size(),
                        child.get_field_offsetof(),
                        child.get_bitfield_width() if child.is_bitfield() else None,
                    )
                )
        bases = [
            c.type.get_canonical().spelling
            for c in cursor.get_children()
            if c.kind == cx.CursorKind.CXX_BASE_SPECIFIER
        ]
        return (
            cursor.kind,
            cursor.type.get_size(),
            cursor.type.get_align(),
            members,
            bases,
        )

    def location(self, cursor):
        return {
            "file": self.source(cursor.location.file),
            "line": cursor.location.line,
            "endLine": cursor.extent.end.line,
        }

    def declaration_prefix(self, cursor):
        tokens = (t for t in cursor.get_tokens() if t.kind != cx.TokenKind.COMMENT)
        prefix = [token.spelling for _, token in zip(range(3), tokens)]
        if prefix:
            return prefix
        # Cross-file macro expansions can have an empty token range. Read the
        # prefix where the declaration was spelled, including unsaved TU files.
        spelling = cx.conf.lib.clang_getSpellingLocation
        spelling.argtypes = [
            cx.SourceLocation,
            POINTER(cx.c_object_p),
            POINTER(c_uint),
            POINTER(c_uint),
            POINTER(c_uint),
        ]
        spelling.restype = None
        file, offset = cx.c_object_p(), c_uint()
        spelling(cursor.extent.start, byref(file), None, None, byref(offset))
        if not file:
            return []
        file = cx.File(file)
        tu = cursor.translation_unit
        key = (tu, str(file), offset.value)
        if key not in self.template_token_prefixes:
            contents = cx.conf.lib.clang_getFileContents
            contents.argtypes = [cx.TranslationUnit, cx.File, POINTER(c_size_t)]
            contents.restype = c_void_p
            length = c_size_t()
            contents(tu, file, byref(length))
            start = cx.SourceLocation.from_offset(tu, file, offset.value)
            end = cx.SourceLocation.from_offset(tu, file, length.value)
            tokens = (
                t
                for t in tu.get_tokens(extent=cx.SourceRange.from_locations(start, end))
                if t.kind != cx.TokenKind.COMMENT
            )
            self.template_token_prefixes[key] = [
                token.spelling for _, token in zip(range(3), tokens)
            ]
        return self.template_token_prefixes[key]

    def record_location(self, cursor):
        if cursor.kind in (
            cx.CursorKind.STRUCT_DECL,
            cx.CursorKind.CLASS_DECL,
            cx.CursorKind.UNION_DECL,
        ):
            primary = cx.conf.lib.clang_getSpecializedCursorTemplate(cursor)
            if (
                primary is not None
                and primary._kind_id != cx.CursorKind.INVALID_FILE.value
            ):
                primary._tu = cursor.translation_unit
                # Instantiations share their template's definition even when
                # declared in the same file or reached through a forward decl.
                # Full specializations own a distinct body; partial ones have
                # CLASS_TEMPLATE_PARTIAL_SPECIALIZATION cursors of their own.
                prefix = self.declaration_prefix(cursor)
                if prefix != ["template", "<", ">"]:
                    # A member template in an instantiated enclosing class can
                    # point to another specialization, with a line-only extent.
                    # Follow it to the original definition instead of treating
                    # the intermediate declaration as the template body.
                    while (
                        primary and primary._kind_id != cx.CursorKind.INVALID_FILE.value
                    ):
                        primary._tu = cursor.translation_unit
                        definition = primary.get_definition() or primary
                        if definition.is_definition():
                            if not prefix or prefix[0] not in (
                                "template",
                                "extern",
                                "class",
                                "struct",
                                "union",
                            ):
                                # CIndex macro expansions can expose only the
                                # invocation even for spelling locations.
                                # Shared member declarations prove an instance;
                                # an unknown empty body keeps its own location.
                                def member_sources(declaration):
                                    return [
                                        (
                                            f.spelling,
                                            str(f.location.file),
                                            f.location.offset,
                                        )
                                        for f in self.fields(declaration)
                                    ]

                                members = member_sources(cursor)
                                if not members or members != member_sources(definition):
                                    return self.location(cursor)
                            return self.location(definition)
                        primary = cx.conf.lib.clang_getSpecializedCursorTemplate(
                            primary
                        )
        return self.location(cursor)

    def reconcile_injected_template(self, previous, cursor, old_signature, signature):
        if previous.translation_unit is not cursor.translation_unit:
            return False
        if previous.kind in TEMPLATES and cursor.kind in (
            cx.CursorKind.CLASS_DECL,
            cx.CursorKind.STRUCT_DECL,
            cx.CursorKind.UNION_DECL,
        ):
            template, injected = previous, cursor
            template_signature, injected_signature = old_signature, signature
        elif cursor.kind in TEMPLATES and previous.kind in (
            cx.CursorKind.CLASS_DECL,
            cx.CursorKind.STRUCT_DECL,
            cx.CursorKind.UNION_DECL,
        ):
            template, injected = cursor, previous
            template_signature, injected_signature = signature, old_signature
        else:
            return False
        if (
            tuple(map(nullable, old_signature[1:3]))
            != tuple(map(nullable, signature[1:3]))
            or old_signature[4] != signature[4]
        ):
            return False
        template_members = self.fields(template)
        injected_members = self.fields(injected)
        anonymous_declarations = {
            self.declaration_location(c)
            for c in template.get_children()
            if c.kind in RECORDS and c.is_anonymous()
        }
        # CIndex omits implicit anonymous fields from a template's children,
        # but exposes them through the injected class type at the same location.
        omitted = [
            f
            for f in injected_members
            if self.declaration_location(f.type.get_declaration())
            in anonymous_declarations
            and f not in template_members
        ]
        visible_members = [
            member
            for member, field in zip(injected_signature[3], injected_members)
            if field not in omitted
        ]
        if template_signature[3] != visible_members:
            return False
        if omitted:
            self.template_fields[template] = injected_members
        return True

    def collect(self, tu):
        # CXFile addresses can be reused after a translation unit is released.
        self.file_handles.clear()
        visited = set()

        def visit(cursor):
            kind = cursor.kind
            if kind in LITERALS:
                return
            if kind == cx.CursorKind.TYPE_REF:
                declaration = cursor.referenced
                # CIndex references have no children. Revisiting a known
                # declaration through another TypeRef adds no types or fields.
                if (
                    not declaration
                    or declaration.kind not in RECORDS
                    or declaration in visited
                ):
                    return
            file = cursor_file(cursor)
            if (kind in RECORDS or kind in TYPEDEFS) and not file:
                return
            # Only record/field declarations are reached by the extra type
            # links below. Ordinary AST children form a tree; hashing every
            # expression adds costly CIndex calls without breaking any cycles.
            if kind in RECORDS or kind == cx.CursorKind.FIELD_DECL:
                if cursor in visited:
                    return
                visited.add(cursor)
            if file and not self.relative(file):
                return
            if kind == cx.CursorKind.LAMBDA_EXPR:
                fields = self.fields(cursor.type.get_declaration())
                initializers = [
                    child
                    for child in cursor.get_children()
                    if child.kind.is_expression()
                ]
                if len(fields) == len(initializers):
                    for field, initializer in zip(fields, initializers):
                        parameter = initializer.referenced
                        if (
                            field.type.get_canonical().kind not in ARRAYS
                            or parameter is None
                            or parameter.kind != cx.CursorKind.PARM_DECL
                        ):
                            continue
                        function = parameter.semantic_parent
                        arguments = function.type.get_canonical().argument_types()
                        for declaration, type_ in zip(
                            function.get_arguments(), arguments
                        ):
                            if (
                                declaration == parameter
                                and type_.kind == cx.TypeKind.POINTER
                            ):
                                # CIndex reports the written array parameter type
                                # for a copy capture; the function's canonical
                                # signature supplies its actual decayed pointer.
                                self.capture_types[field] = type_
            if kind in TYPEDEFS:
                base = cursor.underlying_typedef_type.get_canonical()
                decl = base.get_declaration()
                if decl.kind in RECORDS:
                    keep_alias = not self.function_local(cursor) or self.function_local(
                        decl
                    )
                    if keep_alias:
                        self.typedefs.append((decl, cursor.spelling))
                    yield decl
                    if keep_alias:
                        self.type_aliases[self.usr(cursor)] = cursor
            definition = kind in RECORDS and cursor.is_definition()
            if kind in RECORDS and not definition:
                self.forward_declarations[self.usr(cursor)][
                    self.declaration_location(cursor)
                ] = cursor
            if definition:
                definitions = self.definitions[self.usr(cursor)]
                location = self.declaration_location(cursor)
                previous = definitions.get(location)
                if previous is not None:
                    old_signature = self.definition_signature(previous)
                    signature = self.definition_signature(cursor)
                    if self.reconcile_injected_template(
                        previous, cursor, old_signature, signature
                    ):
                        if kind in TEMPLATES:
                            definitions[location] = cursor
                    elif old_signature != signature:
                        raise ValueError(
                            f"Inconsistent definition of {cursor.spelling!r} at "
                            f"{location[0]}:{location[1]} across translation units"
                        )
                else:
                    definitions[location] = cursor
                # Instantiated template fields are not necessarily AST children.
                for field in self.fields(cursor):
                    yield field
            if kind in (
                cx.CursorKind.FIELD_DECL,
                cx.CursorKind.VAR_DECL,
                cx.CursorKind.PARM_DECL,
                cx.CursorKind.CXX_BASE_SPECIFIER,
            ):
                decl, _ = self.target_declaration(cursor.type)
                if decl.kind in RECORDS:
                    yield decl
            if kind == cx.CursorKind.TYPE_REF:
                decl = cursor.referenced
                if decl and decl.kind in RECORDS:
                    yield decl
            if kind in FUNCTIONS:
                decl, _ = self.target_declaration(cursor.result_type)
                if decl.kind in RECORDS:
                    yield decl
            for child in self.ast_children(cursor, COLLECTION_KIND_IDS):
                yield child

        pending = [iter([tu.cursor])]
        while pending:
            try:
                cursor = next(pending[-1])
            except StopIteration:
                pending.pop()
            else:
                pending.append(visit(cursor))

    def ast_children(self, cursor, kind_ids):
        """Flatten intermediate AST nodes in CIndex, preserving traversal order."""
        if self.native_walk is None:
            self.native_walk = NativeWalk(
                cx,
                self.relative,
                [COLLECTION_KIND_IDS, REFERENCE_KIND_IDS],
                LITERAL_KIND_IDS,
            )
        native = self.native_walk.children(cursor, kind_ids)
        if native is not None:
            return native
        children, errors = [], []
        tu = cursor.translation_unit

        def visitor(child, _parent, output):
            try:
                # CIndex guarantees non-null child cursors. Reading the C
                # struct's kind avoids a guarded Python property per expression.
                if child._kind_id in LITERAL_KIND_IDS:
                    return 1
                child._tu = tu
                if child._kind_id in kind_ids:
                    output.append(child)
                    return 1
                file = cursor_file(child)
                if file and not self.relative(file):
                    return 1
                # Still visit every expression subtree: lambdas and statement
                # expressions can contain connected local type declarations.
                return 2
            except BaseException as error:
                # ctypes cannot propagate exceptions through the C callback;
                # re-raise outside it, including interruption requests.
                errors.append(error)
                return 0

        visit = cx.conf.lib.clang_visitChildren
        visit(cursor, visit.argtypes[1](visitor), children)
        if errors:
            raise errors[0]
        return children

    def target_declaration(self, type_):
        base = type_.get_canonical()
        relation = "embedded"
        while base.kind in ARRAYS | POINTERS | {cx.TypeKind.ATOMIC}:
            if base.kind == cx.TypeKind.ATOMIC:
                # The C API exposes this even in bindings without a Python method.
                value_type = cx.conf.lib.clang_Type_getValueType
                value_type.argtypes = [cx.Type]
                value_type.restype = cx.Type
                value = value_type(base)
                value._tu = base.translation_unit
                base = value.get_canonical()
            elif base.kind in POINTERS:
                relation = "pointer"
                base = base.get_pointee().get_canonical()
            else:
                if relation != "pointer":
                    relation = "array"
                base = base.element_type.get_canonical()
        decl = base.get_declaration()
        return decl, relation

    def target(self, type_):
        decl, relation = self.target_declaration(type_)
        target = self.identity(decl) if decl.kind in RECORDS else None
        if (
            target
            and not self.unresolved_targets
            and not self.relative(cursor_file(decl))
            and not self.relative(cursor_file(decl.canonical))
        ):
            # Multiple TUs can contain an owned and an external type sharing
            # a USR. An owned forward declaration remains a valid opaque target.
            target = None
        return (
            target if self.unresolved_targets or target in self.cursors else None
        ), relation

    def fields(self, cursor):
        if cursor.kind == cx.CursorKind.ENUM_DECL or not cursor.is_definition():
            return []
        if cursor.type.kind == cx.TypeKind.INVALID:
            if cursor in self.template_fields:
                return self.template_fields[cursor]
            return [
                c for c in cursor.get_children() if c.kind == cx.CursorKind.FIELD_DECL
            ]
        return list(cursor.type.get_fields())

    def members(self, cursor):
        fields = self.fields(cursor)
        if cursor.kind not in TEMPLATES:
            return fields
        # A primary template has no CXType. Its explicit anonymous record
        # declarations still declare embedded members, even when CIndex omits
        # their implicit FieldDecl and no injected class type is referenced.
        declarations = [
            c
            for c in cursor.get_children()
            if c.kind == cx.CursorKind.FIELD_DECL
            or (c.kind in RECORDS and anonymous_record(c))
        ]
        present = {member_declaration(f) for f in fields}
        missing = [
            c for c in declarations if c.kind in RECORDS and c.canonical not in present
        ]
        if not missing:
            return fields
        positions = {member_declaration(c): i for i, c in enumerate(declarations)}
        return sorted(
            [*fields, *missing], key=lambda c: positions[member_declaration(c)]
        )

    def _anonymous_member(self, parent, declaration, index):
        type_ = declaration.type
        target, relation = self.target(type_)
        size = nullable(type_.get_size())
        return {
            "id": f"{self.identity(parent)}@FI@anonymous{index}",
            "name": f"(anonymous {index + 1})",
            "type": "anonymous " + declaration.kind.name.split("_")[0].lower(),
            "canonicalType": self.type_spelling(type_.get_canonical().spelling),
            "target": target,
            "relation": relation,
            "anonymous": True,
            # A dependent primary template has no record layout yet.
            "offsetBits": None,
            "size": size,
            "sizeBits": size * 8 if size is not None else None,
            "bitfield": False,
            "location": self.location(declaration),
            "comment": clean_comment(declaration.raw_comment),
            "reserved": False,
        }

    def function_local(self, cursor):
        parent = cursor.semantic_parent
        while parent and parent.kind != cx.CursorKind.TRANSLATION_UNIT:
            if parent.kind in FUNCTIONS:
                return True
            parent = parent.semantic_parent
        return False

    def _field(self, f, i):
        type_ = self.capture_types.get(f, f.type)
        target, relation = self.target(type_)
        # An unnamed record type can still have a named field. Bind the precise
        # C API directly for Python bindings without is_anonymous_record_decl.
        anonymous = anonymous_record(type_.get_declaration())
        bitfield = f.is_bitfield()
        size = nullable(type_.get_size())
        if type_.get_canonical().kind in (
            cx.TypeKind.LVALUEREFERENCE,
            cx.TypeKind.RVALUEREFERENCE,
        ):
            tu = f.translation_unit
            if tu not in self.pointer_sizes:
                self.pointer_sizes[tu] = pointer_size(tu)
            size = self.pointer_sizes[tu]
        field = {
            "id": self.identity(f),
            "name": f"(anonymous {i + 1})" if anonymous else f.spelling,
            "type": (
                "anonymous " + type_.get_declaration().kind.name.split("_")[0].lower()
            )
            if anonymous
            else self.type_spelling(type_.spelling),
            "canonicalType": self.type_spelling(type_.get_canonical().spelling),
            "target": target,
            "relation": relation,
            "anonymous": anonymous,
            "offsetBits": nullable(f.get_field_offsetof()),
            "size": size,
            "sizeBits": nullable(f.get_bitfield_width())
            if bitfield
            else (size * 8 if size is not None else None),
            "bitfield": bitfield,
            "location": self.location(f),
            "comment": clean_comment(f.raw_comment),
            "reserved": bool(re.match(r"(?:reserved|rsvd|res_)", f.spelling, re.I)),
        }
        return field

    def materialize(self):
        self.cursors = {
            self.identity(cursor): cursor
            for definitions in self.definitions.values()
            for cursor in definitions.values()
        }
        for usr, declarations in self.forward_declarations.items():
            origins = [f"{usr}@forward:{file}:{line}" for file, line, _ in declarations]
            self.forward_origins[usr] = origins
            definitions = self.definitions.get(usr, {})
            if not definitions:
                self.cursors[usr] = next(iter(declarations.values()))
            elif len(definitions) == 1:
                target = self.identity(next(iter(definitions.values())))
                self.forward_bindings.update({origin: target for origin in origins})
        self.aliases.clear()
        for decl, name in self.typedefs:
            self.aliases[self.identity(decl)].append(name)
        for id_, c in self.cursors.items():
            aliases = sorted(set(self.aliases[id_]))
            anon = c.is_anonymous() and not aliases
            name = (
                aliases[0]
                if aliases
                else (
                    f"anonymous {c.kind.name.split('_')[0].lower()} @ {c.location.line}"
                    if anon
                    else c.displayname
                    if "<" in c.displayname
                    else c.spelling
                )
            )
            record = {
                "id": id_,
                "name": self.type_spelling(name),
                "tag": "" if anon else self.type_spelling(c.spelling),
                "aliases": aliases,
                "kind": c.kind.name.split("_")[0].lower(),
                "anonymous": anon,
                "size": nullable(c.type.get_size()),
                "align": nullable(c.type.get_align()),
                "location": self.record_location(c),
                "comment": clean_comment(c.raw_comment),
                "fields": [],
                "padding": [],
                "functionLocal": self.function_local(c),
            }
            if not c.is_definition():
                record["incomplete"] = True
            if c.kind == cx.CursorKind.ENUM_DECL:
                parent = c.semantic_parent
                dependent = False
                while parent and parent.kind != cx.CursorKind.TRANSLATION_UNIT:
                    dependent |= parent.kind in TEMPLATES
                    parent = parent.semantic_parent
                record["values"] = [
                    {
                        "name": v.spelling,
                        "value": None if dependent else v.enum_value,
                        "comment": clean_comment(v.raw_comment),
                    }
                    for v in c.get_children()
                    if v.kind == cx.CursorKind.ENUM_CONSTANT_DECL
                ]
            else:
                bases = [
                    b
                    for b in c.get_children()
                    if b.kind == cx.CursorKind.CXX_BASE_SPECIFIER
                ]
                for i, b in enumerate(bases):
                    target, relation = self.target(b.type)
                    size = nullable(b.type.get_size())
                    record["fields"].append(
                        {
                            "id": f"{id_}@base{i}",
                            "name": f"(base {self.type_spelling(b.type.spelling)})",
                            "type": self.type_spelling(b.type.spelling),
                            "canonicalType": self.type_spelling(
                                b.type.get_canonical().spelling
                            ),
                            "target": target,
                            "relation": relation,
                            "anonymous": False,
                            "offsetBits": None,
                            "size": size,
                            "sizeBits": size * 8 if size is not None else None,
                            "bitfield": False,
                            "location": self.location(b),
                            "comment": "",
                            "reserved": False,
                        }
                    )
                for i, f in enumerate(self.members(c)):
                    field = (
                        self._anonymous_member(c, f, i)
                        if f.kind in RECORDS
                        else self._field(f, i)
                    )
                    record["fields"].append(field)
                    self.field_ids.add(field["id"])
                virtual = any(
                    method.is_virtual_method()
                    for method in c.get_children()
                    if method.kind
                    in (cx.CursorKind.CXX_METHOD, cx.CursorKind.DESTRUCTOR)
                )
                if (
                    record["kind"] in ("struct", "class")
                    and record["size"] is not None
                    and not bases
                    and not virtual
                    and c.is_definition()
                ):
                    record["padding"] = _padding(record["fields"], record["size"])
            self.records[id_] = record
        for id_, cursor in self.type_aliases.items():
            underlying = cursor.underlying_typedef_type
            decl = underlying.get_canonical().get_declaration()
            if decl.kind in RECORDS and self.identity(decl) in self.cursors:
                self.alias_targets[id_] = self.identity(decl)
                self.location(cursor)
                continue  # Same record type; its aliases already retain this name.
        return self.records

    def references(self, tu):
        self.file_handles.clear()

        def visit(c, function=""):
            kind = c.kind
            if kind in LITERALS:
                return
            loc = c.location
            file = loc.file
            if file and not self.relative(file):
                return
            if kind in FUNCTIONS:
                if not c.is_definition():
                    return
                function = c.spelling
            referenced = c.referenced if kind == cx.CursorKind.MEMBER_REF_EXPR else None
            if referenced:
                id_ = self.identity(referenced)
                if id_ in self.field_ids and function:
                    path = self.source(file)
                    if not path or not 1 <= loc.line <= len(self.sources[path]):
                        return
                    key = (path, loc.line, loc.column)
                    self.refs[id_][key] = {
                        "file": path,
                        "line": loc.line,
                        "column": loc.column,
                        "function": function,
                        "text": self.sources[path][loc.line - 1].strip(),
                    }
            for child in self.ast_children(c, REFERENCE_KIND_IDS):
                yield child, function

        pending = [iter([(tu.cursor, "")])]
        while pending:
            try:
                cursor, function = next(pending[-1])
            except StopIteration:
                pending.pop()
            else:
                pending.append(visit(cursor, function))


def compiler_args(config):
    args = ["-x", "c", f"-std={config.standard}"]
    if config.target:
        args.append(f"--target={config.target}")
    args.append("-fparse-all-comments")
    args.extend("-I" + str(path) for path in config.include_dirs)
    args.extend("-D" + define for define in config.defines)
    return args + list(config.clang_args)


def target_triple(tu):
    """Read the actual target, including when Clang chooses its default."""
    lib = cx.conf.lib
    lib.clang_getTranslationUnitTargetInfo.argtypes = [cx.TranslationUnit]
    lib.clang_getTranslationUnitTargetInfo.restype = c_void_p
    lib.clang_TargetInfo_getTriple.argtypes = [c_void_p]
    lib.clang_TargetInfo_getTriple.restype = cx._CXString
    lib.clang_TargetInfo_dispose.argtypes = [c_void_p]
    lib.clang_TargetInfo_dispose.restype = None
    info = lib.clang_getTranslationUnitTargetInfo(tu)
    if not info:
        raise RuntimeError("Could not determine the translation unit target")
    try:
        raw = lib.clang_TargetInfo_getTriple(info)
        return cx._CXString.from_result(raw)
    finally:
        lib.clang_TargetInfo_dispose(info)


def pointer_size(tu):
    lib = cx.conf.lib
    lib.clang_getTranslationUnitTargetInfo.argtypes = [cx.TranslationUnit]
    lib.clang_getTranslationUnitTargetInfo.restype = c_void_p
    lib.clang_TargetInfo_getPointerWidth.argtypes = [c_void_p]
    lib.clang_TargetInfo_getPointerWidth.restype = c_int
    lib.clang_TargetInfo_dispose.argtypes = [c_void_p]
    lib.clang_TargetInfo_dispose.restype = None
    info = lib.clang_getTranslationUnitTargetInfo(tu)
    if not info:
        raise RuntimeError("Could not determine target pointer width")
    try:
        bits = lib.clang_TargetInfo_getPointerWidth(info)
        if bits <= 0 or bits % 8:
            raise RuntimeError("Invalid target pointer width")
        return bits // 8
    finally:
        lib.clang_TargetInfo_dispose(info)


def compiler_version():
    version_fn = cx.conf.lib.clang_getClangVersion
    version_fn.restype = cx._CXString
    raw_version = version_fn()
    version_string = cx.conf.lib.clang_getCString(raw_version)
    compiler_version = (
        version_string
        if isinstance(version_string, (str, bytes))
        else version_string.value
    )
    if isinstance(compiler_version, bytes):
        compiler_version = compiler_version.decode("utf-8")
    return compiler_version


def resource_directory():
    """Find builtin headers matching the loaded libclang, not an unrelated GCC."""
    major = re.search(r"version (\d+)", compiler_version())
    if not major:
        return None
    major = major[1]
    candidates = []
    compiler = shutil.which(f"clang-{major}") or shutil.which("clang")
    if compiler:
        try:
            result = subprocess.run(
                [compiler, "-print-resource-dir"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            candidates.append(Path(result.stdout.strip()))
        except OSError, subprocess.SubprocessError:
            pass
    candidates.extend(
        [
            Path(f"/usr/lib/clang/{major}"),
            Path(f"/usr/local/lib/clang/{major}"),
            Path(f"/usr/lib/llvm-{major}/lib/clang/{major}"),
        ]
    )
    return next(
        (
            p
            for p in candidates
            if p.name.split(".")[0] == major and (p / "include/stddef.h").is_file()
        ),
        None,
    )
