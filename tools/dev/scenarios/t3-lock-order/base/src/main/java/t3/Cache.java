package t3;

import java.util.HashMap;
import java.util.Map;

/** Evicts under its own lock and records each eviction in the stats. */
public class Cache {
    final Object cacheLock = new Object();
    final Map<String, String> entries = new HashMap<>();
    final Stats stats = new Stats(this);

    public void evict(String key) {
        synchronized (cacheLock) {
            entries.remove(key);
            stats.recordEviction();
        }
    }
}
