package it;

/** R1/R2 ground truth: a variant entry pair, a zero divisor, and the negatives. */
public class Sync {
    private int est;
    private int freq;
    private int clock;
    private int limit = 5;
    private String tag;
    private static int total;

    static {
        total = 0;
    }

    {
        tag = "s";
    }

    /** Partial first constructor: the <init> baseline unions every constructor. */
    public Sync() {
        est = 1;
    }

    public Sync(int f) {
        est = 1;
        freq = 0;
        clock = 0;
    }

    public void connect() {
        est = 2;
        freq = 3;
        clock = 4;
    }

    public void connect_file() {
        est = 2;
        freq = 3;
    }

    public int get_clock() {
        return clock + est;
    }

    /** Same write asymmetry as connect/connect_file, but not a variant pair: silent. */
    public void loadAll() {
        est = 5;
        freq = 6;
        clock = 7;
    }

    public void storeSome() {
        est = 5;
        freq = 6;
    }

    /** Writes only through this-calls; almost-variant name, but no underscore: silent. */
    public void connectAll() {
        connect();
        connect_file();
    }

    public void tick() {
        int q = 100 / freq;
    }

    public void setFreq(int f) {
        this.freq = f;
    }

    /** Non-zero default: divided and set, but never zero, so no R2. */
    public void use() {
        int q = 100 / limit;
    }

    public void setLimit(int l) {
        limit = l;
    }

    /** A local shadowing the field: neither a write nor a read of it. */
    public int shadow() {
        int freq = 3;
        return freq + 1;
    }

    public static void reset() {
        total = 0;
    }
}
