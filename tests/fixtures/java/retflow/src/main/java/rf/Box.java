package rf;

/** A read carried back out of a call by the callee's return value, and its lookalikes. */
public class Box {
    int x;
    int y;

    int compute(int v) {
        return v * 2;
    }

    int read() {
        this.y = 0;
        int v = this.x;
        return v;
    }

    int readTwice(boolean b) {
        if (b) {
            return this.x;
        }
        return 0;
    }

    int readOther() {
        int v = this.x;
        return 5;
    }

    int readCall() {
        int v = this.x;
        return compute(v);
    }

    void bump() {
        int v = read();
        this.x = v + 1;
    }

    void bumpOver() {
        int v = read();
        this.x = 5;
    }

    void bumpTwice() {
        int v = readTwice(true);
        this.x = v + 1;
    }

    void bumpOther() {
        int v = readOther();
        this.x = v + 1;
    }

    void bumpCall() {
        int v = readCall();
        this.x = v + 1;
    }

    public void start() {
        new Thread(this::bump).start();
        new Thread(this::bumpOver).start();
        new Thread(this::bumpTwice).start();
        new Thread(this::bumpOther).start();
        new Thread(this::bumpCall).start();
    }
}
