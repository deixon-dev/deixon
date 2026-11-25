package rp;

import java.util.concurrent.atomic.AtomicReference;

/** A step line that holds a lambda: the thread parks before the line once, not again inside the lambda. */
public class Swap {
    final AtomicReference<String> s = new AtomicReference<>("a");

    public void flip() {
        s.updateAndGet(v -> v.equals("a") ? "b" : "a");
    }
}
