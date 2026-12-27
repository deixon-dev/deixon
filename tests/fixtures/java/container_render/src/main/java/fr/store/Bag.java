package fr.store;

import java.util.Collection;

/** R-01 fixture: a project container whose only reader is toString. */
public abstract class Bag<T> implements Collection<T> {
    private Object[] data = new Object[8];
    private int size;

    public boolean add(T t) {
        push(t);
        return true;
    }

    void push(T t) {
        data[0] = t;
        size = size + 1;
    }

    public String toString() {
        return "Bag(" + size + ")";
    }
}
