package fx;

import java.util.concurrent.locks.ReentrantLock;

/** Fixture: locks. Each class's field x is read or written by a thread and by the caller. */
public class Locks {
    /** bad: no lock on either side, a pair */
    public static class Plain {
        private int x;

        public void start() {
            new Thread(() -> x = x + 1).start();
        }

        public int get() {
            return x;
        }
    }

    /** good: both sides synchronized on this object, no pair */
    public static class Synced {
        private int x;

        public void start() {
            new Thread(this::bump).start();
        }

        private synchronized void bump() {
            x++;
        }

        public synchronized int get() {
            return x;
        }
    }

    /** bad: two different monitors, a pair */
    public static class TwoMonitors {
        private final Object a = new Object();
        private final Object b = new Object();
        private int x;

        public void start() {
            new Thread(() -> {
                synchronized (a) {
                    x++;
                }
            }).start();
        }

        public int get() {
            synchronized (b) {
                return x;
            }
        }
    }

    /** good: a ReentrantLock held through try/finally on both sides, no pair */
    public static class Reentrant {
        private final ReentrantLock lock = new ReentrantLock();
        private int x;

        public void start() {
            new Thread(new Runnable() {
                public void run() {
                    lock.lock();
                    try {
                        x++;
                    } finally {
                        lock.unlock();
                    }
                }
            }).start();
        }

        public int get() {
            lock.lock();
            try {
                return x;
            } finally {
                lock.unlock();
            }
        }
    }

    /** bad: the caller reads before it locks, a pair */
    public static class LockedLate {
        private final ReentrantLock lock = new ReentrantLock();
        private int x;

        public void start() {
            new Thread(this::bump).start();
        }

        private void bump() {
            lock.lock();
            try {
                x++;
            } finally {
                lock.unlock();
            }
        }

        public int get() {
            int v = x;
            lock.lock();
            lock.unlock();
            return v;
        }
    }

    /** good: the callee's access is under the caller's monitor (an entry lockset), no pair */
    public static class CalleeHeld {
        private int x;

        public void start() {
            new Thread(() -> {
                synchronized (this) {
                    inc();
                }
            }).start();
        }

        private void inc() {
            x++;
        }

        public synchronized int get() {
            return x;
        }
    }

    /** bad: the helper is called with the monitor at one site and without it at another: its entry lockset is the
     *  intersection (none), so its write still pairs with the synchronized reader */
    public static class MixedEntry {
        private int x;

        public void start() {
            new Thread(() -> {
                synchronized (this) {
                    inc();
                }
                inc();
            }).start();
        }

        private void inc() {
            x++;
        }

        public synchronized int get() {
            return x;
        }
    }
}
