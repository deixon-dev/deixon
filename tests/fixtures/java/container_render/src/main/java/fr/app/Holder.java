package fr.app;

import fr.store.Bag;

/** R-01 fixture: outside callers that write through add and render through toString. */
public class Holder {
    private final Bag<String> items = null;

    public void track(String s) {
        items.add(s);
    }

    public void show() {
        System.out.println(items.toString());
    }

    public void start() {
        new Thread(() -> track("x")).start();
        new Thread(() -> show()).start();
    }
}
