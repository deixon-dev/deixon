package rp;

import dev.deixon.replay.Harness;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Threads a and b each increment once; the property: the count is 2. */
public class LostUpdate implements Harness {
    @Override
    public Object setup(int copies) {
        return new Counter();
    }

    @Override
    public Map<String, Runnable> workers(Object ctx, List<String> threads) {
        Counter c = (Counter) ctx;
        Map<String, Runnable> w = new HashMap<>();
        for (String t : threads) {
            w.put(t, c::inc);
        }
        return w;
    }

    @Override
    public String check(Object ctx) {
        int x = ((Counter) ctx).x;
        return x == 2 ? null : "lost update: x = " + x + ", not 2";
    }
}
