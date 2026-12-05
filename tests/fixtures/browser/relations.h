#pragma once

typedef struct interface { unsigned kind; } interface_t;
typedef struct base_context { interface_t interface; } base_context_t;
typedef struct implementation { unsigned flags; base_context_t base; } implementation_t;
typedef struct item { unsigned value; } item_t;
typedef struct generic_bag { void *head; } generic_bag_t;
typedef struct owner { generic_bag_t items; generic_bag_t unrelated; } owner_t;
