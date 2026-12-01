package it;

/** R3 ground truth: a compared-and-stored cache fires; a compare that never stores does not. */
public class Mux {
    private int[] values;
    private int[] counts;
    private int target;

    public Mux() {
        values = new int[0];
        counts = new int[0];
        target = -1;
    }

    public void cachem(int[] fresh) {
        if (values == fresh) {
            return;
        }
        values = fresh;
    }

    public boolean peek(int[] f) {
        return values == f;
    }

    /** `counts` is compared only through the loop alias `v`: fires via the alias. */
    public void resync(int[] fresh) {
        for (int v : counts) {
            if (v == fresh.length) {
                counts = fresh;
            }
        }
    }

    public int[] get() {
        return values;
    }
}
