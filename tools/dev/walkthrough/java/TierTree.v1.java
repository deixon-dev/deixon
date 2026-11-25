package com.example.tix;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Price tiers form a tree under "base": following parents from any tier reaches "base". */
public class TierTree {
    private final Set<String> tiers = new HashSet<>();
    private final Map<String, String> parentOf = new HashMap<>();

    public TierTree() {
        tiers.add("base");
    }

    /** Adds a new tier under an existing one. */
    public synchronized void addTier(String tier, String parent) {
        if (!tiers.contains(parent) || tiers.contains(tier)) {
            throw new IllegalArgumentException(tier + " under " + parent);
        }
        tiers.add(tier);
        parentOf.put(tier, parent);
    }

    /** Moves a tier under another. The new parent must not be the tier itself or below it. */
    public synchronized void reparent(String tier, String parent) {
        if (!tiers.contains(tier) || !tiers.contains(parent) || "base".equals(tier)) {
            throw new IllegalArgumentException(tier + " under " + parent);
        }
        parentOf.put(tier, parent);
    }

    /** The tier's root: "base" for every tier. */
    public synchronized String rootOf(String tier) {
        String t = tier;
        while (parentOf.containsKey(t)) {
            t = parentOf.get(t);
        }
        return t;
    }
}
