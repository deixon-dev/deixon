package ct;

/** M1 fixture: a project subclass of a container: it joins the container's family. */
public class Stack<T> extends Bag<T> {
    public void pushTwice(T t) {
        add(t);
        add(t);
    }
}
