package cf;

/** A read through a returner, carried down an argument chain, and its lookalikes. */
public class Mixed {
    int x;
    int y;

    int read() {
        this.y = 0;
        int v = this.x;
        return v;
    }

    int readConst() {
        int v = this.x;
        return 5;
    }

    void store(int p) {
        this.y = 0;
        this.x = p;
    }

    void outer(int p) {
        store(p);
    }

    void bump() {
        int v = read();
        store(v + 1);
    }

    void bumpChain() {
        int v = read();
        outer(v);
    }

    void bumpConst() {
        int v = readConst();
        store(v);
    }

    void bumpLiteral() {
        int v = 5;
        store(v);
    }

    void bumpBoth() {
        int v = read(), w = this.y;
        store(w);
    }

    void bumpLater() {
        int v = readConst();
        store(this.x);
    }

    public void start() {
        new Thread(this::bump).start();
        new Thread(this::bumpChain).start();
        new Thread(this::bumpConst).start();
        new Thread(this::bumpLiteral).start();
        new Thread(this::bumpBoth).start();
        new Thread(this::bumpLater).start();
    }
}
