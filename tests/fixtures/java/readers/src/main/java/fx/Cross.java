package fx;

/** Cross-context shape: a paired thread read plus a same-context read that never pairs. */
public class Cross {
    private int level;

    public void launch() {
        new Thread(this::drive).start();
        new Thread(this::sense).start();
    }

    private void drive() {
        level = 1;
        check();
    }

    private void check() {
        int l = level;
        consume(l);
    }

    private void sense() {
        int l = level;
        consume(l);
    }

    private void consume(int l) {
        if (l < 0) {
            throw new IllegalStateException();
        }
    }
}
