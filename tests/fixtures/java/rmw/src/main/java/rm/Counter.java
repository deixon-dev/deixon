package rm;

/** A read-modify-write, an overwrite, a write through a call, and a read and a write in two methods. */
public class Counter {
    int x;

    int compute(int v) {
        return v * 2;
    }

    void inc() {
        int v = this.x;
        this.x = v + 1;
    }

    void over() {
        int v = this.x;
        this.x = 5;
    }

    void calc() {
        int v = this.x;
        this.x = compute(v);
    }

    void readOnly() {
        int v = this.x;
    }

    void writeOnly() {
        this.x = 7;
    }

    public void start() {
        new Thread(this::inc).start();
        new Thread(this::over).start();
        new Thread(this::calc).start();
        new Thread(this::readOnly).start();
        new Thread(this::writeOnly).start();
    }

    int getX() {
        return x;
    }

    void setX(int v) {
        this.x = v;
    }

    void log() {
    }

    int getLogged() {
        log();
        return x;
    }

    void viaAccessors() {
        int v = getX();
        setX(v + 1);
    }

    void overwriteAccessors() {
        int v = getX();
        setX(5);
    }

    void viaLogged() {
        int v = getLogged();
        setX(v + 1);
    }
}
