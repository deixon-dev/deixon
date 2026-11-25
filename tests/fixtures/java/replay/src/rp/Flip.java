package rp;

import dev.deixon.replay.Harness;

import java.util.List;
import java.util.Map;

/** One thread flips once; the property: the value is "b". */
public class Flip implements Harness {
    @Override
    public Object setup(int copies) {
        return new Swap();
    }

    @Override
    public Map<String, Runnable> workers(Object ctx, List<String> threads) {
        Swap s = (Swap) ctx;
        return Map.of(threads.get(0), s::flip);
    }

    @Override
    public String check(Object ctx) {
        String v = ((Swap) ctx).s.get();
        return v.equals("b") ? null : "s = " + v;
    }
}
