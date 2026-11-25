package af;

/** A read carried by a call's argument into the callee's write, and its lookalikes. */
public class Box {
    int x;
    int y;

    void store(int p) {
        this.y = 0;
        this.x = p;
    }

    void storeConst(int p) {
        this.y = 0;
        this.x = 5;
    }

    void storeReassigned(int p) {
        p = 3;
        this.x = p;
    }

    void storeTwo(int p, int q) {
        this.y = q;
        this.x = p;
    }

    void storeSwap(int p, int q) {
        this.y = p;
        this.x = q;
    }

    void bump() {
        int v = this.x;
        store(v + 1);
    }

    void bumpConst() {
        int v = this.x;
        storeConst(v);
    }

    void bumpReassigned() {
        int v = this.x;
        storeReassigned(v);
    }

    void bumpTwice() {
        int v = this.x;
        store(v);
        store(v);
    }

    void bumpLiteral() {
        int v = this.x;
        store(7);
    }

    void bumpTwo() {
        int v = this.x;
        storeTwo(v, 0);
    }

    void bumpSwap() {
        int v = this.x;
        storeSwap(v, 0);
    }

    public void start() {
        new Thread(this::bump).start();
        new Thread(this::bumpConst).start();
        new Thread(this::bumpReassigned).start();
        new Thread(this::bumpTwice).start();
        new Thread(this::bumpLiteral).start();
        new Thread(this::bumpTwo).start();
        new Thread(this::bumpSwap).start();
    }
}
