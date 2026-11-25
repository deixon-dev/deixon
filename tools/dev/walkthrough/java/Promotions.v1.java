package com.example.tix;

/** Ends a promotion: its tier goes back directly under "base". */
public class Promotions {
    private final TierTree tiers;

    public Promotions(TierTree tiers) {
        this.tiers = tiers;
    }

    public void end(String promoTier) {
        tiers.reparent(promoTier, "base");
    }
}
