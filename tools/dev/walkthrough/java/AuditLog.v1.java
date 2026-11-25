package com.example.tix;

import java.util.ArrayList;
import java.util.List;

/** An append-only record of what the service did. Written only from the service's audit thread. */
class AuditLog {
    private final List<String> entries = new ArrayList<>();
    private int count;

    void append(String entry) {
        entries.add(entry);
        count = count + 1;
    }

    int count() {
        return count;
    }
}
