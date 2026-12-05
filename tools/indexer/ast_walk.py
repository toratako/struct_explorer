"""Optional native CIndex traversal; extraction also works without a C compiler."""

import ctypes as c
import shutil
import subprocess
import sys
import tempfile
import weakref
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def library():
    # A private temporary directory avoids loading somebody else's cached code.
    # Nothing is installed; unsupported hosts retain the Python visitor.
    compiler = shutil.which("cc")
    if sys.platform != "linux" or not compiler:
        return None
    temporary = tempfile.TemporaryDirectory(prefix="struct-explorer-ast-")
    output = Path(temporary.name) / "walk.so"
    try:
        subprocess.run(
            [
                compiler,
                "-std=c11",
                "-O2",
                "-fPIC",
                "-shared",
                str(Path(__file__).with_suffix(".c")),
                "-o",
                str(output),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        result = c.CDLL(str(output))
        # CDLL keeps the temporary directory alive until this process exits.
        result.temporary = temporary
        return result
    except OSError, subprocess.SubprocessError:
        temporary.cleanup()
        return None


class NativeWalk:
    def __init__(self, cx, relative, kinds, literals):
        self.cx = cx
        self.state = None
        self.tu = None
        self.errors = []
        self.lib = library()
        if self.lib is None:
            return
        lib = self.lib
        lib.cursor_size.restype = lib.location_size.restype = c.c_size_t
        if lib.cursor_size() != c.sizeof(cx.Cursor) or lib.location_size() != c.sizeof(
            cx.SourceLocation
        ):
            self.lib = None
            return
        callback = c.CFUNCTYPE(c.c_int, c.c_void_p)
        lib.create_walk.argtypes = [c.c_void_p, c.c_void_p, c.c_void_p, callback]
        lib.create_walk.restype = c.c_void_p
        lib.destroy_walk.argtypes = [c.c_void_p]
        lib.destroy_walk.restype = None
        lib.free_children.argtypes = [c.POINTER(cx.Cursor)]
        lib.free_children.restype = None
        lib.walk_children.argtypes = [
            c.c_void_p,
            cx.Cursor,
            c.POINTER(c.c_ubyte),
            c.POINTER(c.c_ubyte),
            c.c_size_t,
            c.POINTER(c.POINTER(cx.Cursor)),
            c.POINTER(c.c_size_t),
        ]
        self.kind_count = max(set().union(*kinds, literals)) + 1
        self.bitmaps = {}
        for items in [*kinds, literals]:
            bitmap = (c.c_ubyte * self.kind_count)()
            for value in items:
                bitmap[value] = 1
            self.bitmaps[id(items)] = bitmap
        self.literals = self.bitmaps[id(literals)]
        method, errors = weakref.WeakMethod(relative), self.errors

        def keep_file(file):
            try:
                return bool(method()(cx.File(c.cast(file, cx.c_object_p))))
            except BaseException as error:
                errors.append(error)
                return -1

        self.keep_file = callback(keep_file)

    def __del__(self):
        if self.state:
            self.lib.destroy_walk(self.state)

    def children(self, cursor, kinds):
        if self.lib is None:
            return None
        tu = cursor.translation_unit
        if self.tu is not tu:
            if self.state:
                self.lib.destroy_walk(self.state)
            self.tu = tu
            self.state = self.lib.create_walk(
                c.cast(self.cx.conf.lib.clang_visitChildren, c.c_void_p),
                c.cast(self.cx.conf.lib.clang_getCursorLocation, c.c_void_p),
                c.cast(self.cx.conf.lib.clang_getInstantiationLocation, c.c_void_p),
                self.keep_file,
            )
            if not self.state:
                raise MemoryError()
        items, count = c.POINTER(self.cx.Cursor)(), c.c_size_t()
        error = self.lib.walk_children(
            self.state,
            cursor,
            self.bitmaps[id(kinds)],
            self.literals,
            self.kind_count,
            c.byref(items),
            c.byref(count),
        )
        try:
            if error:
                if self.errors:
                    raise self.errors.pop()
                raise MemoryError()
            # Copy each value before freeing the C array; cursors retain their TU.
            children = [
                self.cx.Cursor.from_buffer_copy(items[index])
                for index in range(count.value)
            ]
            for child in children:
                child._tu = tu
            return children
        finally:
            self.lib.free_children(items)
