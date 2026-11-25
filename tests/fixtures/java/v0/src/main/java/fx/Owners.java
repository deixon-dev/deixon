package fx;

/** Fixture: owners and allocation sites. */
public class Owners {
    /** a configuration object users set up; pools keep their own copy */
    public static class Config {
        private boolean x;

        public static Config copy(Config c) {
            return c == null ? null : new Config();       // a null branch is no object: still returns_new
        }

        public void setX(boolean v) {
            x = v;
        }

        public boolean getX() {
            return x;
        }
    }

    /** escaped: the pool stores a copy, its thread reads through a local bound to the field; the caller sets the
     *  user's object. A candidate, but owner_only with a sharing question, not a cross-context fact */
    public static class Pool {
        private Config config = new Config();

        public void setConfig(Config c) {
            this.config = Config.copy(c);
        }

        public void start() {
            new Thread(this::evict).start();
        }

        private void evict() {
            Config ac = this.config;
            if (ac.getX()) {
                System.out.println("x");
            }
        }
    }

    public static class Other {
        private int x;

        public void setX(int v) {
            x = v;
        }

        public int getX() {
            return x;
        }
    }

    /** none: two owned fields of different classes' objects... the same class here, two fields, two sites */
    public static class TwoOwned {
        private Other a = new Other();
        private Other b = new Other();

        public void start() {
            new Thread(() -> a.setX(1)).start();
        }

        private void readB() {
            b.getX();
        }

        public void work() {
            new Thread(this::readB).start();
        }
    }

    /** hard: the field holds what a parameter passes (not owned): a cross-context fact */
    public static class Given {
        private Other o;

        public Given(Other o) {
            this.o = o;
        }

        public void start() {
            new Thread(() -> o.setX(2)).start();
        }
    }

    /** hard: a thread uses an object a parameter passed (an unknown receiver outside the caller context) */
    public static class Loose {
        public void start(Other o) {
            new Thread(() -> o.setX(3)).start();
        }
    }

    public static class Box {
        private int x;

        public void setX(int v) {
            x = v;
        }

        public int getX() {
            return x;
        }

        static Box pass(Box b) {
            return b;
        }
    }

    /** hard: the field is filled by a function that returns its argument, not a new object: not owned */
    public static class Unowned {
        private Box c = Box.pass(null);

        public void start() {
            new Thread(() -> c.setX(4)).start();
        }
    }

    /** a self-referential local (``n = n.next``): resolving its owner must terminate (the recursion guard) */
    public static class Chain {
        private Chain next;
        private int x;

        public int sum() {
            int total = 0;
            Chain n = this;
            while (n != null) {
                total += n.x;
                n = n.next;
            }
            return total;
        }
    }
}
