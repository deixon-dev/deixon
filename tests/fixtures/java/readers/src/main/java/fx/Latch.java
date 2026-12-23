package fx;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Writes-only shape: two tasks store the flag; no read of it is recorded anywhere. */
public class Latch {
    private final ExecutorService pool = Executors.newFixedThreadPool(2);
    private int armed;

    public void arm() {
        pool.submit(() -> {
            armed = 1;
        });
    }

    public void disarm() {
        pool.submit(() -> {
            armed = 0;
        });
    }
}
