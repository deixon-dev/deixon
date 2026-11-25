package br;

/** Writes behind integer comparisons of one field with a literal. */
public class Gate {
    int count;
    int done;

    void take() {
        if (count > 0) {
            done = 1;
        }
    }

    void zero() {
        if (count == 0) {
            done = 1;
        }
    }

    void flipped() {
        if (0 < count) {
            done = 1;
        }
    }

    void big() {
        if (count >= 100) {
            done = 1;
        }
    }

    public void start() {
        new Thread(this::take).start();
        new Thread(this::zero).start();
        new Thread(this::flipped).start();
        new Thread(this::big).start();
    }
}
