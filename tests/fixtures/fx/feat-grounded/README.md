# feat-grounded: the break only the code has

The feature says pressing Count always raises the total (R1); the stated context says
the counter shows 0 to 2 (C1). Both are consistent, so the check against stated context
passes this feature: that pass is the known miss this fixture exists for.

The existing counter's real behaviour (CounterI.tla, the published interface): at 2,
Count wraps to 0. R1 is false of the real system. FeatureCheck.tla checks R1 as the
temporal property Rising over an INSTANCE of the interface; it is violated (the 2 -> 0
step). The golden property Cap (n in 0..2, golden.json) holds throughout — the feature
breaks R1, not the cap.

What grounding does: `@grounded CounterI:Inc` on C1 (or R1), instance the interface instead of
re-stating the behaviour, and find this violation through the check.
