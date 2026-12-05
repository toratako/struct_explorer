#pragma once

typedef struct Payload {
    unsigned count;
} Payload;

/** A node with a payload and an optional successor. */
typedef struct Node {
    Payload payload;
    struct Node *next;
} Node;
