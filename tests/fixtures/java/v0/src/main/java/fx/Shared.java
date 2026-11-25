package fx;

/** A field written from two packages (fx and fx2), for the census's multi-writer reason. */
public class Shared {
    public int v;

    public void set() {
        v = 1;
    }
}
