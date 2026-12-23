package fx;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Read/write mix: a read-modify-write task beside a write-only task on one counter. */
public class Tally {
    private final ExecutorService pool = Executors.newFixedThreadPool(2);
    private int n;

    public void bump() {
        pool.submit(() -> {
            int v = n;
            n = v + 1;
        });
    }

    public void reset() {
        pool.submit(() -> {
            n = 0;
        });
    }
}
