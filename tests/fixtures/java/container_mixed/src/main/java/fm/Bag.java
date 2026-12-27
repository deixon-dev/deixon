package fm;

import java.util.Collection;

/** R-01 fixture: a project container whose push splits one update across two critical sections, and whose reset writes the size with no lock. */
public abstract class Bag<T> implements Collection<T> {
    private Object[] data = new Object[8];
    private int size;

    public boolean add(T t) {
        push(t);
        return true;
    }

    void push(T t) {
        int s;
        synchronized (this) {
            s = size;
        }
        synchronized (this) {
            data[s] = t;
            size = s + 1;
        }
    }

    void reset() {
        size = 0;
    }
}
