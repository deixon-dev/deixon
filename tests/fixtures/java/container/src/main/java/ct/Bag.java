package ct;

import java.util.Collection;

/** M1 fixture: a project container (a Collection) with no lock of its own. */
public class Bag<T> implements Collection<T> {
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

    public boolean remove(Object o) {
        size = size - 1;
        data[size] = null;
        return true;
    }

    public Cursor cursor() {
        return new Cursor();
    }

    public class Cursor {
        public void stepIn(T t) {
            push(t);
        }
    }
}
