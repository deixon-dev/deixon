package fx;

import java.util.concurrent.LinkedBlockingQueue;

/** Fluent chains on fresh objects, and the anonymous classes they create. */
public class Chains {
    public interface Setter {
        void set();
    }

    public static class B {
        private final LinkedBlockingQueue<B> queue;
        private Object w;
        private int mode;

        B(LinkedBlockingQueue<B> queue) {
            this.queue = queue;
        }

        public B watch(Object x) {
            w = x;
            return this;
        }

        public Setter mode(int m) {
            return new Setter() {
                public void set() {
                    mode = m;
                }
            };
        }

        /** hands this to the consumer */
        public void go() {
            queue.offer(this);
        }

        public B goFirst() {
            queue.offer(this);
            return this;
        }

        /** hands this on, then writes */
        public void goThenSet(Object x) {
            queue.offer(this);
            w = x;
        }

        /** another object, not this */
        public B peer() {
            return peer;
        }

        private B peer;

        void consume() {
            System.out.println(w + " " + mode);
        }
    }

    public interface Maker {
        B make();
    }

    public static class F implements Maker {
        final LinkedBlockingQueue<B> queue = new LinkedBlockingQueue<>();
        private final B shared = new B(queue);

        public B make() {
            return new B(queue);
        }

        public B shared() {
            return shared;
        }

        public void start() {
            new Thread(() -> {
                while (true) {
                    try {
                        queue.take().consume();
                    } catch (InterruptedException e) {
                        return;
                    }
                }
            }).start();
        }
    }

    /** Good: two threads each build their own B and hand it off last. */
    public static class Fresh {
        private final F f = new F();

        public void start(Object x) {
            new Thread(() -> f.make().watch(x).go()).start();
            new Thread(() -> f.make().watch(x).go()).start();
        }
    }

    /** Good: the anonymous Setter writes its creator's mode, on a fresh B. */
    public static class FreshAnon {
        private final F f = new F();

        public void start() {
            new Thread(() -> f.make().mode(1).set()).start();
            new Thread(() -> f.make().mode(2).set()).start();
        }
    }

    /** Bad: handed off first, then written. */
    public static class PublishedFirst {
        private final F f = new F();

        public void start(Object x) {
            new Thread(() -> f.make().goFirst().watch(x)).start();
        }
    }

    /** Bad: the root is a field's object, not a fresh one. */
    public static class NotFresh {
        private final F f = new F();

        public void start(Object x) {
            new Thread(() -> f.shared().watch(x).go()).start();
        }
    }

    /** Bad: the chain's object is kept after it. */
    public static class Kept {
        private final F f = new F();
        private B kept;

        public void start(Object x) {
            new Thread(() -> {
                kept = f.make().watch(x);
            }).start();
        }
    }

    /** Bad: the anonymous Setter of a shared B. */
    public static class NotFreshAnon {
        private final F f = new F();

        public void start() {
            new Thread(() -> f.shared().mode(3).set()).start();
        }
    }

    /** Bad: the call that hands the object on writes after it. */
    public static class WritesAfter {
        private final F f = new F();

        public void start(Object x) {
            new Thread(() -> f.make().goThenSet(x)).start();
        }
    }

    /** Bad: a middle call returns another object. */
    public static class Middle {
        private final F f = new F();

        public void start(Object x) {
            new Thread(() -> f.make().peer().watch(x).go()).start();
        }
    }

    /** Good: the factory is called through an interface; its one implementation returns new. */
    public static class FreshIface {
        private final Maker mk = new F();

        public void start(Object x) {
            new Thread(() -> mk.make().watch(x).go()).start();
            new Thread(() -> mk.make().watch(x).go()).start();
        }
    }
}
