package it;

/** R2 ground truth: one open division fires; guarded, &&-guarded and set-first do not. */
public class Guards {
    private int rate = 0;
    private int size = 0;
    private int band = 0;
    private int total = 0;

    public Guards() {
    }

    public void load(int r) {
        rate = r;
        size = r;
        band = r;
    }

    public int speed() {
        int a = 100 / rate;
        return a;
    }

    public int guarded() {
        if (rate != 0) {
            return 100 / rate;
        }
        return 0;
    }

    public int andGuarded() {
        if (size > 0 && 100 / size > 1) {
            return 1;
        }
        return 0;
    }

    public int setFirst() {
        band = 5;
        return 100 / band;
    }
}
