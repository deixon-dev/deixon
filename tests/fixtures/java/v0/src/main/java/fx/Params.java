package fx;

import java.util.Iterator;
import java.util.concurrent.LinkedBlockingQueue;

/** Parameter values from call sites, and dispatch narrowed to the receiver's known classes. */
public class Params {
    public static class Deque implements Iterable<Object> {
        public Iterator<Object> iterator() {
            return new Itr();
        }
    }

    public static class Itr implements Iterator<Object> {
        int x;

        public boolean hasNext() {
            return x < 3;
        }

        public Object next() {
            x++;
            return null;
        }
    }

    /** another project Iterator, never passed to drain */
    public static class Other implements Iterator<Object> {
        int y;

        public boolean hasNext() {
            return false;
        }

        public Object next() {
            y++;
            return null;
        }
    }

    /** Good: drain's iterator is only ever the deque's. */
    public static class Drainer {
        private final Deque deque = new Deque();

        public void start() {
            new Thread(() -> drain(deque.iterator())).start();
        }

        private void drain(Iterator<Object> it) {
            it.next();
        }

        /** Bad: public, so any iterator may come in. */
        public void drainPublic(Iterator<Object> it) {
            it.next();
        }

        public void startPublic() {
            new Thread(() -> drainPublic(deque.iterator())).start();
        }

        /** Bad: drainMixed gets the deque's iterator and whatever a caller of feed passes. */
        private void drainMixed(Iterator<Object> it) {
            it.next();
        }

        public void feed(Iterator<Object> given) {
            drainMixed(given);
        }

        public void startMixed() {
            new Thread(() -> drainMixed(deque.iterator())).start();
        }

        /** Good: the deque's iterator and a JDK list's: only Itr.next is project code. */
        private void drainBoth(Iterator<Object> it) {
            it.next();
        }

        public void startBoth() {
            new Thread(() -> {
                drainBoth(deque.iterator());
                drainBoth(new java.util.ArrayList<Object>().iterator());
            }).start();
        }

        public void startFeed(Iterator<Object> given) {
            new Thread(() -> feed(given)).start();
        }
    }

    /** Bad: a local holding this is not a fresh object. */
    public static class SelfLocal {
        int v;

        public void start() {
            new Thread(() -> bump()).start();
        }

        private void bump() {
            SelfLocal me = this;
            me.v++;
        }

        public void set(int x) {
            v = x;
        }
    }

    /** Bad: Holder.mine is a new Task, which Op.t (any Task that submitted itself) may also hold. */
    public static class Holder {
        final Task mine = new Task(new LinkedBlockingQueue<>());

        public void start() {
            new Thread(() -> mine.run()).start();
        }
    }

    public static class Task {
        int x;
        final LinkedBlockingQueue<Op> queue;

        Task(LinkedBlockingQueue<Op> queue) {
            this.queue = queue;
        }

        public void set(int v) {
            x = v;
        }

        public void submit() {
            queue.offer(new Op(this));
        }

        void run() {
            x++;
        }
    }

    /** Good: Op.t only ever holds the Task that built it. */
    public static class Op {
        final Task t;

        Op(Task t) {
            this.t = t;
        }

        void go() {
            t.run();
        }
    }

    public static class Consumer {
        final LinkedBlockingQueue<Op> queue = new LinkedBlockingQueue<>();

        public void start() {
            new Thread(() -> {
                try {
                    Op op = queue.take();
                    op.go();
                } catch (InterruptedException e) {
                    return;
                }
            }).start();
        }
    }

    /** Bad: Op2.t is built with this and with a public method's parameter. */
    public static class Op2 {
        final Task t;

        Op2(Task t) {
            this.t = t;
        }

        void go() {
            t.run();
        }
    }

    public static class Mixed {
        final LinkedBlockingQueue<Op2> queue = new LinkedBlockingQueue<>();

        public void add(Task given) {
            queue.offer(new Op2(given));
        }

        public void start() {
            new Thread(() -> {
                try {
                    queue.take().go();
                } catch (InterruptedException e) {
                    return;
                }
            }).start();
        }
    }

    public static class Task2 extends Task {
        Task2(LinkedBlockingQueue<Op> q) {
            super(q);
        }

        public void again() {
            new Op2(this).go();
        }
    }

    /** An iterator class used only by Mixed2 (accesses of one function merge per context). A ListIterator, which
     *  no other fixture calls, so no other path reaches it by class-hierarchy dispatch (never compiled: partial). Private,
     *  as LinkedBlockingDeque.AbstractItr is: its methods are no caller entries */
    private static class Itr2 implements java.util.ListIterator<Object> {
        int w;

        public boolean hasNext() {
            return w < 3;
        }

        public Object next() {
            w++;
            return null;
        }
    }

    private static class Deque2 {
        public java.util.ListIterator<Object> iterator() {
            return new Itr2();
        }
    }

    /** good: drainBoth gets the project deque's iterator and a JDK list's (fresh), under the monitor;
     *  walk iterates its own fresh iterator unlocked (X2: confined, no pair within the caller context) */
    public static class Mixed2 {
        private final Deque2 deque = new Deque2();
        private final java.util.ArrayList<Object> list = new java.util.ArrayList<>();

        public synchronized void prune() {
            drainBoth(deque.iterator());
            drainBoth(list.listIterator());
        }

        private void drainBoth(java.util.ListIterator<Object> it) {
            it.next();
        }

        public void walk() {
            java.util.ListIterator<Object> own = deque.iterator();
            own.next();
        }

        /** bad: a parameter fed only library-made values is not fresh */
        public void onlyLib() {
            libOnly(list.listIterator());
        }

        private void libOnly(java.util.ListIterator<Object> it) {
            it.hasNext();
        }
    }

    private static class Itr3 implements java.util.ListIterator<Object> {
        int v;

        public boolean hasNext() {
            return v < 3;
        }

        public Object next() {
            v++;
            return null;
        }
    }

    /** bad: Itr3.next is reached through a fresh local and through a field: one access, owners fresh and not;
     *  it still pairs within the caller context */
    public static class Mixed3 {
        private final Itr3 kept = new Itr3();

        public void walk() {
            java.util.ListIterator<Object> own = new Itr3();
            own.next();
        }

        public void bumpKept() {
            kept.next();
        }
    }

    private static class Itr4 implements java.util.ListIterator<Object> {
        int u;

        public Object next() {
            u++;
            return null;
        }
    }

    /** Kept is used under m by a thread and by a caller; walk uses a fresh Itr4 unlocked. The caller's access of
     *  Itr4.u has both owners; its lockset is the kept node's (m), so it does not pair with the thread's */
    public static class Mixed4 {
        private final Object m = new Object();
        private final Itr4 kept = new Itr4();

        public void start() {
            new Thread(() -> {
                synchronized (m) {
                    kept.next();
                }
            }).start();
        }

        public void bump() {
            synchronized (m) {
                kept.next();
            }
        }

        public void walk() {
            java.util.ListIterator<Object> own = new Itr4();
            own.next();
        }
    }

    private static class Itr5 implements java.util.ListIterator<Object> {
        int s;

        public Object next() {
            s++;
            return null;
        }
    }

    /** bad: the caller's use of kept is unlocked: the pair stays */
    public static class Mixed5 {
        private final Object m = new Object();
        private final Itr5 kept = new Itr5();

        public void start() {
            new Thread(() -> {
                synchronized (m) {
                    kept.next();
                }
            }).start();
        }

        public void bump() {
            kept.next();
        }

        public void walk() {
            synchronized (m) {
                java.util.ListIterator<Object> own = new Itr5();
                own.next();
            }
        }
    }

    /** A config class; the caller's setters write the caller's own object */
    public static class Cfg {
        boolean flag;
        int limit;

        public void setFlag(boolean b) {
            flag = b;
        }

        public void setLimit(int l) {
            limit = l;
        }

        public boolean isFlag() {
            return flag;
        }

        public int getLimit() {
            return limit;
        }

        static Cfg copy(Cfg from) {
            return new Cfg();
        }
    }

    /** Owner keeps its own copy of the config and never returns it; its thread reads the copy through a local
     *  argument and a captured parameter */
    public static class Owner {
        private Cfg cfg = new Cfg();
        private final java.util.List<Object> items = new java.util.ArrayList<>();

        public void setCfg(Cfg given) {
            cfg = Cfg.copy(given);
        }

        public void start() {
            new Thread(() -> prune()).start();
        }

        public void startBad() {
            new Thread(() -> {
                pruneTwice();
                pruneAnon();
                drainMulti();
            }).start();
        }

        private void prune() {
            final Cfg c = this.cfg;
            drain(c);
            drainVia(c);
        }

        /** The lambda passes the captured parameter on as an argument */
        private void drainVia(Cfg cfg) {
            items.forEach(x -> limitOf(cfg));
        }

        private int limitOf(Cfg k) {
            return k.getLimit();
        }

        /** bad: a captured local with two values is passed as "?" */
        private void drainMulti() {
            final Cfg c;
            if (items.isEmpty()) {
                c = new Cfg();
            } else {
                c = this.cfg;
            }
            items.forEach(x -> limitOfMulti(c));
        }

        private int limitOfMulti(Cfg k) {
            return k.getLimit();
        }

        private void drain(Cfg cfg) {
            items.forEach(x -> {
                if (cfg.isFlag()) {
                    return;
                }
            });
            if (cfg.getLimit() > 0) {
                return;
            }
        }

        /** bad: a local assigned twice is not followed */
        private void pruneTwice() {
            Cfg c = this.cfg;
            if (items.isEmpty()) {
                c = new Cfg();
            }
            drainTwice(c);
        }

        private void drainTwice(Cfg cfg) {
            if (cfg.getLimit() > 1) {
                return;
            }
        }

        /** bad: an anonymous class's captured variable keeps today's "?" */
        private void pruneAnon() {
            final Cfg c = this.cfg;
            drainAnon(c);
        }

        private void drainAnon(Cfg cfg) {
            Runnable r = new Runnable() {
                public void run() {
                    items.forEach(x -> {
                        if (cfg.isFlag()) {
                            return;
                        }
                    });
                }
            };
            r.run();
        }
    }
}
