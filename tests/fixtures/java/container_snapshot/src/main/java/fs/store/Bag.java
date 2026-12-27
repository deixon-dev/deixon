package fs.store;

import java.util.Collection;

/** R-01 fixture: a project container (a Collection) with no lock of its own. */
public abstract class Bag<T> implements Collection<T> {
    private Object[] data = new Object[8];
    private int size;

    public boolean add(T t) {
        push(t);
        return true;
    }

    void push(T t) {
        data[size] = t;
        size = size + 1;
    }

    public int count() {
        return size;
    }

    public boolean ready() {
        return true;
    }
}
