package gd;

import java.util.List;

/** The Java twins of the Python guard and flow shapes. */
public class Shapes {
    boolean closed, busy, flag;
    int a, b, c, d, e, x, z, y;
    List<Integer> items;

    boolean ready() {
        return true;
    }

    void f(int n) {
        if (closed) {
            return;
        }
        while (busy) {
            if (n > 0) {
                a = 1;
            } else if (ready()) {
                b = 2;
            } else {
                c = 3;
            }
        }
        for (int i : items) {
            y = flag
                ? 1
                : 2;
        }
        try {
            d = 4;
        } finally {
            e = 5;
        }
        switch (n) {
            case 7:
                x = 7;
                break;
            default:
                x = 0;
        }
        z = 0;
    }

    void g() {
        int v = this.x;
        this.x = v + 1;
    }

    void h() {
        x++;
    }

    void k() {
        int v = this.x;
        v = 0;
        this.x = v;
    }

    void m() {
        int v = this.x;
        int w = v;
        this.x = w * 2;
    }

    void c() {
        int v = this.x;
        this.x = Math.abs(v);
    }

    void b(boolean ok) {
        int v = this.x;
        if (ok) {
            v = 0;
        }
        this.x = v;
    }

    void lam() {
        if (busy) {
            Runnable r = () -> {
                z = 1;
            };
            r.run();
        }
    }
}
