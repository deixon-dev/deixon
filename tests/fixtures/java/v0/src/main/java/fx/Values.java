package fx;

import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;

/** Fixture: final fields, atomics and collections. */
public class Values {
    /** good: a final field is immutable after construction, no candidate */
    public static class Final {
        private final int x;

        public Final(int x) {
            this.x = x;
        }

        public void start() {
            new Thread(() -> System.out.println(x)).start();
        }

        public int get() {
            return x;
        }
    }

    /** good: an AtomicInteger's operations are internally synchronised, no pair */
    public static class Atomic {
        private final AtomicInteger x = new AtomicInteger();

        public void start() {
            new Thread(() -> x.incrementAndGet()).start();
        }

        public int get() {
            return x.get();
        }
    }

    /** good: a ConcurrentHashMap put against a get, no pair */
    public static class Concurrent {
        private final Map<String, Integer> x = new ConcurrentHashMap<>();

        public void start() {
            new Thread(() -> x.put("k", 1)).start();
        }

        public Integer get() {
            return x.get("k");
        }
    }

    /** bad: a plain HashMap the same way, a pair */
    public static class Plain {
        private final Map<String, Integer> x = new HashMap<>();

        public void start() {
            new Thread(() -> x.put("k", 1)).start();
        }

        public Integer get() {
            return x.get("k");
        }
    }
}
