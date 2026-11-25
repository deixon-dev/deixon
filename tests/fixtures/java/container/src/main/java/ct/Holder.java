package ct;

/** M1 fixture: the class that shares one Bag between a started thread and its callers, without a lock. */
public class Holder {
    private final Bag<String> items = new Bag<>();
    private final Stack<String> stack = new Stack<>();
    private final Counter counter = new Counter();
    private int tracked;

    public void track(String s) {
        items.add(s);
        tracked = tracked + 1;
    }

    public void untrack(String s) {
        items.remove(s);
    }

    public void scan(String s) {
        items.cursor().stepIn(s);
    }

    public void stackIt(String s) {
        stack.pushTwice(s);
    }

    public void count() {
        counter.bump();
    }

    public void start() {
        new Thread(() -> {
            track("x");
            untrack("x");
            scan("y");
            stackIt("z");
            count();
        }).start();
    }
}
