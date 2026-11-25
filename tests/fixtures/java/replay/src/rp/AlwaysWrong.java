package rp;

import dev.deixon.replay.Harness;

import java.util.List;
import java.util.Map;

/** One thread increments once; the property wrongly asks for 2, so it fails whatever the order. */
public class AlwaysWrong implements Harness {
    @Override
    public Object setup(int copies) {
        return new Counter();
    }

    @Override
    public Map<String, Runnable> workers(Object ctx, List<String> threads) {
        Counter c = (Counter) ctx;
        return Map.of(threads.get(0), c::inc);
    }

    @Override
    public String check(Object ctx) {
        int x = ((Counter) ctx).x;
        return x == 2 ? null : "x = " + x + ", not 2";
    }
}
