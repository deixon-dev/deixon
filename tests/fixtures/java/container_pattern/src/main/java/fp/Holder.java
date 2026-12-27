package fp;

/** R-01 fixture: the outside caller, started twice. */
public class Holder {
    private final Bag<String> items = null;

    public void track(String s) {
        items.add(s);
    }

    public void start() {
        new Thread(() -> track("x")).start();
        new Thread(() -> track("y")).start();
    }
}
