package rp;

/** The same read and write under the object's monitor: two threads cannot both read before either writes. */
public class LockedCounter {
    int x;

    public synchronized void inc() {
        int v = x;
        x = v + 1;
    }
}
