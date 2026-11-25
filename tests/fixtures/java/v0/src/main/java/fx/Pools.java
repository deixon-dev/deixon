package fx;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Fixture: executors and thread subclasses. */
public class Pools {
    /** bad: an executor task against the caller, a pair; and the pool's workers against each other */
    public static class Task {
        private final ExecutorService pool = Executors.newFixedThreadPool(4);
        private int x;

        public void submit() {
            pool.submit(() -> {
                x = x + 1;
            });
        }

        public int get() {
            return x;
        }
    }

    /** good for the same-context pair: a single-thread executor's tasks never overlap */
    public static class Single {
        private final ExecutorService pool = Executors.newSingleThreadExecutor();
        private int x;

        public void submit() {
            pool.execute(this::bump);
        }

        private void bump() {
            x = x + 1;
        }
    }

    /** bad: a Thread subclass's run against the caller, a pair */
    public static class Worker extends Thread {
        private int x;

        @Override
        public void run() {
            x++;
        }

        public int get() {
            return x;
        }

        public static void launch() {
            new Worker().start();
        }
    }
}
