package al;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.locks.ReentrantLock;

/** A class with every kind of field the Alloy skeleton sorts. */
public class Registry {
    static int instances;
    private final Set<String> names = new HashSet<>();
    private final Map<String, Integer> owners = new HashMap<>();
    private int size;
    private final AtomicInteger version = new AtomicInteger();
    private final ReentrantLock lock = new ReentrantLock();
    private String label = "r";
    private int[] slots = new int[4];

    public Registry() {
        instances++;
    }

    public void register(String n) {
        names.add(n);
        size++;
        bump();
    }

    public boolean remove(String n) {
        return names.remove(n);
    }

    private void bump() {
        version.incrementAndGet();
    }

    public static Registry create() {
        return new Registry();
    }
}

/** No container or integer state. */
class Plain {
    private String s = "";

    public String get() {
        return s;
    }
}
