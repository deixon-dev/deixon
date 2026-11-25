package fx;

/** V2 3c fixture: a caller-only race shape (no thread starts) with no contract (the control). */
public class PlainBox {
    public int n;

    public void bump() {
        n++;
    }

}
