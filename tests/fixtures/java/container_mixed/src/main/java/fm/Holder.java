package fm;

/** R-01 fixture: the outside callers, each started on its own thread. */
public class Holder {
    private final Bag<String> items = null;

    public void track(String s) {
        items.add(s);
    }

    public void clear() {
        items.reset();
    }

    public void start() {
        new Thread(() -> track("x")).start();
        new Thread(() -> clear()).start();
    }
}
