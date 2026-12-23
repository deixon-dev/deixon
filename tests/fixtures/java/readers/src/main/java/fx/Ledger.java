package fx;

/** Caller-only shape: no thread reaches this class, so the caller's plain read never pairs. */
public class Ledger {
    private int total;

    public void append(int v) {
        total = total + v;
    }

    public int tally() {
        return total;
    }
}
