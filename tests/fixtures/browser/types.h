#pragma once

/** Shared identity used by two independent branches of the document graph.
 * Multiline comments are also part of the source-highlighting fixture.
 */
typedef union identifier {
    unsigned long long words[4];
    unsigned char bytes[32];
} identifier_t;

typedef enum delivery_mode {
    DELIVERY_LOCAL = 0,
    DELIVERY_REMOTE = 1
} delivery_mode_t;

typedef union access_flags {
    unsigned raw;
    struct {
        unsigned readable : 1;
        unsigned writable : 1;
        unsigned reserved : 30;
    };
} access_flags_t;

/** State and identity of an open document. */
typedef struct management {
    unsigned fatal;
    unsigned count;
    unsigned generation;
    delivery_mode_t mode;
    unsigned long addresses[4];
    identifier_t document_id;
    unsigned reserved[2];
} management_t;

typedef struct storage {
    unsigned char slot;
    unsigned active_mask;
    unsigned reserved[2];
} storage_t;

typedef struct history {
    unsigned version;
    unsigned index;
    identifier_t history_id;
    unsigned reserved;
} history_t;

/** A document with independently inspectable management, storage and history. */
typedef struct document {
    management_t management_fields;
    storage_t storage_fields;
    history_t history_fields;
    unsigned revision;
    unsigned char reserved[32];
} document_t;

typedef struct cache_lock {
    unsigned readers;
    unsigned writer;
} cache_lock_t;

typedef struct cache_entry {
    cache_lock_t lock;
    unsigned address;
    unsigned reserved;
} cache_entry_t;

typedef struct settings {
    unsigned width;
    unsigned height;
    unsigned scale;
    unsigned mode;
} settings_t;

/* Neither policy owner is used in code: reverse references come from declarations. */
typedef union access_policy {
    unsigned raw;
    unsigned char bytes[4];
} access_policy_t;

typedef struct access_request {
    access_policy_t access_policy;
} access_request_t;

typedef struct audit_entry {
    access_policy_t policy;
} audit_entry_t;

/* This intentionally long comment exercises horizontal source scrolling with a fixed line-number gutter: document management, storage, history, shared identities, cache entries, and settings remain readable when the source viewer is narrow. */

#include "branches.h"
#include "relations.h"
