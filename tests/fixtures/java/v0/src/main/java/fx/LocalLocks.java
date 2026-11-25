package fx;

import java.util.concurrent.locks.Lock;
import java.util.concurrent.locks.ReentrantLock;
import java.util.concurrent.locks.ReentrantReadWriteLock;

/** Fixture: locks taken through local variables. */
public class LocalLocks {
    /** good: a read lock and a write lock of one ReadWriteLock, each through a local: no pair */
    public static class ReadWrite {
        private final ReentrantReadWriteLock rw = new ReentrantReadWriteLock();
        private int x;

        public void start() {
            new Thread(this::write).start();
        }

        private void write() {
            Lock l = rw.writeLock();
            l.lock();
            try {
                x++;
            } finally {
                l.unlock();
            }
        }

        public int read() {
            Lock r = rw.readLock();          // another name than the writer's local: the field, not the text, matches
            r.lock();
            try {
                return x;
            } finally {
                r.unlock();
            }
        }
    }

    /** good: one local reassigned from the read lock to the write lock of one field: no pair */
    public static class Upgrade {
        private final ReentrantReadWriteLock rw = new ReentrantReadWriteLock();
        private int x;

        public void start() {
            new Thread(this::bump).start();
        }

        private void bump() {
            Lock lock = rw.readLock();
            lock.lock();
            lock.unlock();
            lock = rw.writeLock();
            lock.lock();
            try {
                x++;
            } finally {
                lock.unlock();
            }
        }

        public int get() {
            rw.readLock().lock();
            try {
                return x;
            } finally {
                rw.readLock().unlock();
            }
        }
    }

    /** good: a local copy of a ReentrantLock field against the field itself: no pair */
    public static class Copy {
        private final ReentrantLock lock = new ReentrantLock();
        private int x;

        public void start() {
            new Thread(() -> {
                Lock mine = this.lock;
                mine.lock();
                try {
                    x++;
                } finally {
                    mine.unlock();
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

    /** bad: a local assigned from two different lock fields: the pair stays */
    public static class TwoFields {
        private final ReentrantLock a = new ReentrantLock();
        private final ReentrantLock b = new ReentrantLock();
        private int x;
        private boolean flag;

        public void start() {
            new Thread(this::bump).start();
        }

        private void bump() {
            Lock l = a;
            if (flag) {
                l = a;
            } else {
                l = b;
            }
            l.lock();
            try {
                x++;
            } finally {
                l.unlock();
            }
        }

        public int get() {
            b.lock();
            try {
                return x;
            } finally {
                b.unlock();
            }
        }
    }

    /** bad: a local assigned from a method call and from a field: not every assignment names the field */
    public static class Mixed {
        private final ReentrantLock lock = new ReentrantLock();
        private int x;
        private boolean flag;

        public void start() {
            new Thread(this::bump).start();
        }

        private Lock pick() {
            return new ReentrantLock();
        }

        private void bump() {
            Lock l = pick();
            if (flag) {
                l = lock;
            }
            l.lock();
            try {
                x++;
            } finally {
                l.unlock();
            }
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

    /** bad: a lock parameter: the pair stays */
    public static class Param {
        private final ReentrantLock lock = new ReentrantLock();
        private int x;

        public void start() {
            new Thread(() -> bump(lock)).start();
        }

        private void bump(Lock given) {
            given.lock();
            try {
                x++;
            } finally {
                given.unlock();
            }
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
}
