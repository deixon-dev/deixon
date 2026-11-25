package com.example.tix;

import java.util.List;

/** Applies a pricing team's tier moves, given as "tier,newParent" lines. */
public class TierImporter {
    private final TierTree tiers;

    public TierImporter(TierTree tiers) {
        this.tiers = tiers;
    }

    /** Moves each listed tier under its new parent; returns how many moves it applied. */
    public int apply(List<String> moves) {
        int n = 0;
        for (String line : moves) {
            String[] parts = line.split(",", 2);
            tiers.reparent(parts[0].trim(), parts[1].trim());
            n++;
        }
        return n;
    }
}
