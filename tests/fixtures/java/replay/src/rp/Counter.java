package rp;

/** A lost update: read, then write, with no lock. */
public class Counter {
    int x;

    public void inc() {
        int v = x;
        x = v + 1;
    }
}
