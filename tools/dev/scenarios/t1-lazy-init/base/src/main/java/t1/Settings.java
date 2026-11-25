package t1;

import java.util.HashMap;
import java.util.Map;

/** Settings, loaded on first use. Read by the scheduler's refresh job. */
class Settings {
    private Map<String, String> cache;
    int loads;

    String get(String key) {
        if (cache == null) {
            cache = load();
        }
        return cache.get(key);
    }

    private Map<String, String> load() {
        loads = loads + 1;
        return new HashMap<>();
    }
}
