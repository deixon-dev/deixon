package fx;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Caller shape: a pool task stores the slot; a caller-side reader reads it. */
public class Mailbox {
    private final ExecutorService pool = Executors.newFixedThreadPool(2);
    private String slot;

    public void deliver(String m) {
        pool.submit(() -> {
            slot = m;
        });
    }

    public String peek() {
        return slot;
    }
}
