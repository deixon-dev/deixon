package bn;

/** A write under a guard on a modelled field, the same write bare, and a guard the model leaves out. */
public class Gate {
    boolean closed;
    int n;

    void put() {
        if (!closed) {
            n = n + 1;
        }
    }

    void bare() {
        n = n + 1;
    }

    void check() {
        if (n > 3) {
            closed = true;
        }
    }

    public void start() {
        new Thread(this::put).start();
        new Thread(this::bare).start();
        new Thread(this::check).start();
    }
}
