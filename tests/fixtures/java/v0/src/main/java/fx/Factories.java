package fx;

import com.google.common.collect.Maps;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/** Fixture: collections from library factories. */
public class Factories {
    /** good: Guava's concurrent map: a thread's put against the caller's iteration is no pair */
    public static class GuavaMap {
        private final Map<String, Integer> x = Maps.newConcurrentMap();

        public void start() {
            new Thread(() -> x.put("k", 1)).start();
        }

        public int count() {
            int n = 0;
            for (Integer v : x.values()) {
                n += v;
            }
            return n;
        }
    }

    /** good: the JDK's concurrent key set */
    public static class KeySet {
        private final Set<String> x = ConcurrentHashMap.newKeySet();

        public void start() {
            new Thread(() -> x.add("k")).start();
        }

        public boolean has() {
            return x.contains("k");
        }
    }

    /** bad: Guava's plain HashMap factory: the pair stays */
    public static class PlainMap {
        private final Map<String, Integer> x = Maps.newHashMap();

        public void start() {
            new Thread(() -> x.put("k", 1)).start();
        }

        public Integer get() {
            return x.get("k");
        }
    }
}
