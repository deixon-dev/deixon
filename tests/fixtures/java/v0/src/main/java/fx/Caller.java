package fx;

/** Fixture: the caller's own pairs, and virtual dispatch. */
public class Caller {
    /** bad: a caller read-then-write with no lock, a caller-read-then-write candidate */
    public static class Counter {
        private int x;

        public void inc() {
            x = x + 1;
        }
    }

    /** bad: the thread calls handle() on a Base, and Derived overrides it: the override's write pairs */
    public static class Base {
        protected int x;

        public void handle() {
        }

        public void start() {
            new Thread(this::handle).start();
        }
    }

    public static class Derived extends Base {
        @Override
        public void handle() {
            x = 2;
        }

        public int get() {
            return x;
        }
    }
}
