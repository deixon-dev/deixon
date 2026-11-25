package cf;

/** Reads carried down chains of calls into a write, and back up chains of returns, and their lookalikes. */
public class Box {
    int x;
    int y;

    void inner(int q) {
        this.y = 0;
        this.x = q;
    }

    void outer(int p) {
        inner(p);
    }

    void bump() {
        int v = this.x;
        outer(v + 1);
    }

    void mid3(int p) {
        outer(p);
    }

    void bump3() {
        int v = this.x;
        mid3(v);
    }

    void mid4(int p) {
        mid3(p);
    }

    void bump4() {
        int v = this.x;
        mid4(v);
    }

    void outerConst(int p) {
        inner(0);
    }

    void bumpConst() {
        int v = this.x;
        outerConst(v);
    }

    void outerTwice(int p) {
        inner(p);
        inner(p);
    }

    void bumpTwice() {
        int v = this.x;
        outerTwice(v);
    }

    void outerRedef(int p) {
        p = 4;
        inner(p);
    }

    void bumpRedef() {
        int v = this.x;
        outerRedef(v);
    }

    void left(int p) {
        inner(p);
    }

    void right(int p) {
        inner(p);
    }

    void bumpBoth() {
        int v = this.x;
        left(v);
        right(v);
    }

    int readInner() {
        this.y = 0;
        int v = this.x;
        return v;
    }

    int read() {
        int w = readInner();
        return w;
    }

    int readDirect() {
        return readInner();
    }

    int readConstInner() {
        int v = this.x;
        return 5;
    }

    int readConst() {
        int w = readConstInner();
        return w;
    }

    void rbump() {
        int v = read();
        this.x = v + 1;
    }

    void rbumpDirect() {
        int v = readDirect();
        this.x = v + 1;
    }

    void rbumpConst() {
        int v = readConst();
        this.x = v + 1;
    }

    public void start() {
        new Thread(this::bump).start();
        new Thread(this::bump3).start();
        new Thread(this::bump4).start();
        new Thread(this::bumpConst).start();
        new Thread(this::bumpTwice).start();
        new Thread(this::bumpRedef).start();
        new Thread(this::bumpBoth).start();
        new Thread(this::rbump).start();
        new Thread(this::rbumpDirect).start();
        new Thread(this::rbumpConst).start();
    }
}
