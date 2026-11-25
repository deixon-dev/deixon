package rp;

import dev.deixon.replay.Harness;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** As LostUpdate, on LockedCounter. */
public class LockedLostUpdate implements Harness {
    @Override
    public Object setup(int copies) {
        return new LockedCounter();
    }

    @Override
    public Map<String, Runnable> workers(Object ctx, List<String> threads) {
        LockedCounter c = (LockedCounter) ctx;
        Map<String, Runnable> w = new HashMap<>();
        for (String t : threads) {
            w.put(t, c::inc);
        }
        return w;
    }

    @Override
    public String check(Object ctx) {
        int x = ((LockedCounter) ctx).x;
        return x == 2 ? null : "lost update: x = " + x + ", not 2";
    }
}
