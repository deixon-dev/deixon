package br;

/** A write behind a Boolean guard, and its lookalikes (a call, two fields, an integer test). */
public class Valve {
    boolean closed;
    boolean open;
    int n;
    int m;

    boolean ready() {
        return true;
    }

    void put() {
        if (!closed) {
            n = n + 1;
        }
    }

    void withCall() {
        if (!closed && ready()) {
            n = n + 1;
        }
    }

    void twoFields() {
        if (!closed && open) {
            n = n + 1;
        }
    }

    void count() {
        if (n == 0) {
            m = 1;
        }
    }

    public void start() {
        new Thread(this::put).start();
        new Thread(this::withCall).start();
        new Thread(this::twoFields).start();
        new Thread(this::count).start();
    }
}
