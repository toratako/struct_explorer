#include "types.h"

void update_catalog(catalog_t *catalog, unsigned value)
{
    catalog->management_fields.count = value;
    catalog->child_index_3 = value;
}
