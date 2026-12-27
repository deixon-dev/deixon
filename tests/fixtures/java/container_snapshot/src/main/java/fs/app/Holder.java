package fs.app;

import fs.store.Bag;
import net.jcip.annotations.GuardedBy;

/** R-01 fixture: the outside caller of the container, in another package. */
public class Holder {
    private final Bag<String> items = null;

    @GuardedBy("items")
    public void track(String s) {
        items.add(s);
    }

    public int show() {
        return items.count();
    }

    public boolean ping() {
        return items.ready();
    }

    public void start() {
        new Thread(() -> track("x")).start();
        new Thread(() -> track("y")).start();
    }
}
