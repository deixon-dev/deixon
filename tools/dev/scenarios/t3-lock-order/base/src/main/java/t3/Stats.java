package t3;

/** Counters about the cache, read by the monitoring endpoint. */
public class Stats {
    final Object statsLock = new Object();
    final Cache cache;
    int evictions;
    int size;

    Stats(Cache cache) {
        this.cache = cache;
    }

    void recordEviction() {
        synchronized (statsLock) {
            evictions = evictions + 1;
        }
    }

    public int[] snapshot() {
        synchronized (statsLock) {
            return new int[] {evictions, size};
        }
    }
}
