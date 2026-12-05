/* Flatten CIndex children without crossing into Python for every expression.
 * Function pointers keep this helper compatible with the loaded libclang.
 */
#include <clang-c/Index.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned (*VisitChildren)(CXCursor, CXCursorVisitor, CXClientData);
typedef CXSourceLocation (*CursorLocation)(CXCursor);
typedef void (*LocationFile)(CXSourceLocation, CXFile *, unsigned *, unsigned *,
                             unsigned *);
typedef int (*KeepFile)(CXFile);

typedef struct {
    uintptr_t file;
    int keep;
} FileEntry;

typedef struct {
    VisitChildren visit;
    CursorLocation location;
    LocationFile file;
    KeepFile keep;
    FileEntry *files;
    size_t count, capacity;
} Walk;

typedef struct {
    Walk *walk;
    const unsigned char *kinds, *literals;
    size_t kind_count;
    CXCursor *items;
    size_t count, capacity;
    int error;
} Request;

size_t cursor_size(void) { return sizeof(CXCursor); }
size_t location_size(void) { return sizeof(CXSourceLocation); }

Walk *create_walk(VisitChildren visit, CursorLocation location, LocationFile file,
                  KeepFile keep) {
    Walk *walk = calloc(1, sizeof(*walk));
    if (walk) {
        walk->visit = visit;
        walk->location = location;
        walk->file = file;
        walk->keep = keep;
    }
    return walk;
}

void destroy_walk(Walk *walk) {
    if (walk) {
        free(walk->files);
        free(walk);
    }
}

void free_children(CXCursor *items) { free(items); }

static int keep_file(Walk *walk, CXFile file) {
    uintptr_t key = (uintptr_t)file;
    size_t low = 0, high = walk->count;
    while (low < high) {
        size_t middle = low + (high - low) / 2;
        if (walk->files[middle].file < key)
            low = middle + 1;
        else
            high = middle;
    }
    if (low < walk->count && walk->files[low].file == key)
        return walk->files[low].keep;
    int keep = walk->keep(file);
    if (keep < 0)
        return keep;
    if (walk->count == walk->capacity) {
        size_t capacity = walk->capacity ? walk->capacity * 2 : 64;
        FileEntry *files = realloc(walk->files, capacity * sizeof(*files));
        if (!files)
            return -1;
        walk->files = files;
        walk->capacity = capacity;
    }
    memmove(walk->files + low + 1, walk->files + low,
            (walk->count - low) * sizeof(*walk->files));
    walk->files[low] = (FileEntry){key, keep};
    ++walk->count;
    return keep;
}

static enum CXChildVisitResult visitor(CXCursor child, CXCursor parent,
                                       CXClientData data) {
    (void)parent;
    Request *request = data;
    Walk *walk = request->walk;
    if (child.kind < request->kind_count && request->literals[child.kind])
        return CXChildVisit_Continue;
    if (child.kind < request->kind_count && request->kinds[child.kind]) {
        if (request->count == request->capacity) {
            size_t capacity = request->capacity ? request->capacity * 2 : 16;
            CXCursor *items = realloc(request->items, capacity * sizeof(*items));
            if (!items) {
                request->error = 1;
                return CXChildVisit_Break;
            }
            request->items = items;
            request->capacity = capacity;
        }
        request->items[request->count++] = child;
        return CXChildVisit_Continue;
    }
    CXFile file = NULL;
    walk->file(walk->location(child), &file, NULL, NULL, NULL);
    if (file) {
        int keep = keep_file(walk, file);
        if (keep < 0) {
            request->error = 1;
            return CXChildVisit_Break;
        }
        if (!keep)
            return CXChildVisit_Continue;
    }
    return CXChildVisit_Recurse;
}

int walk_children(Walk *walk, CXCursor cursor, const unsigned char *kinds,
                  const unsigned char *literals, size_t kind_count, CXCursor **items,
                  size_t *count) {
    Request request = {
        .walk = walk, .kinds = kinds, .literals = literals, .kind_count = kind_count};
    walk->visit(cursor, visitor, &request);
    *items = request.items;
    *count = request.count;
    return request.error;
}
