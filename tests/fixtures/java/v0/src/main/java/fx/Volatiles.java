package fx;

import java.util.HashMap;
import java.util.Map;

/** Fixture: volatile fields. A single volatile access is ordered and atomic; a read-then-write is not. */
public class Volatiles {
    /** good: a flag set by the caller and read by a thread, no candidate */
    public static class Flag {
        private volatile boolean x;

        public void start() {
            new Thread(() -> {
                while (!x) {
                    Thread.onSpinWait();
                }
            }).start();
        }

        public void stop() {
            x = true;
        }
    }

    /** good: a reference published by a setter and read by a thread, no candidate */
    public static class Published {
        private volatile String x;

        public void start() {
            new Thread(() -> System.out.println(x)).start();
        }

        public void set(String v) {
            x = v;
        }
    }

    /** good: two caller setters writing one volatile field, no candidate */
    public static class TwoSetters {
        private volatile int x;

        public void setA() {
            x = 1;
        }

        public void setB() {
            x = 2;
        }
    }

    /** bad: count++ on a volatile in a thread and in the caller, a lost update */
    public static class Counter {
        private volatile int x;

        public void start() {
            new Thread(() -> x++).start();
        }

        public void inc() {
            x++;
        }
    }

    /** bad: a check-then-set on a volatile in the caller, a caller-read-then-write */
    public static class Once {
        private volatile boolean x;

        public void begin() {
            if (!x) {
                x = true;
            }
        }
    }

    /** bad: a volatile field holding a HashMap; the map's contents are not protected */
    public static class MapHolder {
        private volatile Map<String, Integer> x = new HashMap<>();

        public void start() {
            new Thread(() -> x.put("k", 1)).start();
        }

        public Integer get() {
            return x.get("k");
        }
    }
}
