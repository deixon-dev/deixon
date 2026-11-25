package com.example.tix;

import java.util.ArrayList;
import java.util.List;

/** An append-only record of what the service did. Written from the audit thread and the refund pool. */
class AuditLog {
    private final List<String> entries = new ArrayList<>();
    private int count;

    synchronized void append(String entry) {
        entries.add(entry);
        count = count + 1;
    }

    synchronized int count() {
        return count;
    }
}
