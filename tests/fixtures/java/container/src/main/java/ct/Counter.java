package ct;

/** M1 fixture: not a container: its race keeps its own location. */
public class Counter {
    private int n;

    public void bump() {
        n = n + 1;
    }
}
