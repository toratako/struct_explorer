#include "types.h"

unsigned read_document(document_t *document)
{
    return document->management_fields.fatal + document->revision;
}

unsigned read_catalog(catalog_t *catalog)
{
    return catalog->management_fields.count + catalog->child_index_3;
}
