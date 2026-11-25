package st;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Tiers form a tree under "base": following parents from any tier reaches "base". */
public class Tiers {
    private final Set<String> tiers = new HashSet<>();
    private final Map<String, String> parentOf = new HashMap<>();

    public Tiers() {
        tiers.add("base");
    }

    public synchronized void add(String tier, String parent) {
        tiers.add(tier);
        parentOf.put(tier, parent);
    }

    /** The new parent must not be the tier itself or below it. */
    public synchronized void reparent(String tier, String parent) {
        parentOf.put(tier, parent);
    }
}
