package fx;

/** Shared-reader shape: two caller-only counters with one reader over both. */
public class Pair {
    private int alpha;
    private int beta;

    public void setAlpha(int v) {
        alpha = alpha + v;
    }

    public void setBeta(int v) {
        beta = beta + v;
    }

    public int total() {
        return alpha + beta;
    }
}
