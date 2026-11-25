package wn;

/** One method writing a, then b through a helper, then c; a reader on another thread. */
public class Windows {
    int a;
    int b;
    int c;

    void run() {
        a = 1;
        helper();
        c = 3;
    }

    void helper() {
        b = 2;
    }

    void viaLambda() {
        apply(v -> b = v);
    }

    void apply(java.util.function.IntConsumer f) {
        f.accept(2);
    }

    int read() {
        return a + b + c;
    }

    public void start() {
        new Thread(this::run).start();
        new Thread(this::read).start();
    }
}
