package dl;

import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;

/** Deadlock shapes for the static confirmation, good and bad lookalikes. */
public class Deadlocks {

    /** Two monitors taken in opposite orders. */
    public static class Order {
        private final Object a = new Object();
        private final Object b = new Object();
        int n;

        void ab() {
            synchronized (a) {
                synchronized (b) {
                    n++;
                }
            }
        }

        void ba() {
            synchronized (b) {
                synchronized (a) {
                    n--;
                }
            }
        }

        public void start() {
            new Thread(this::ab).start();
            new Thread(this::ba).start();
        }
    }

    /** The same orders, the inner acquisition a tryLock: it returns. */
    public static class Try {
        private final ReentrantLock a = new ReentrantLock();
        private final ReentrantLock b = new ReentrantLock();
        int n;

        void ab() {
            a.lock();
            try {
                if (b.tryLock()) {
                    try { n++; } finally { b.unlock(); }
                }
            } finally {
                a.unlock();
            }
        }

        void ba() {
            b.lock();
            try {
                if (a.tryLock()) {
                    try { n--; } finally { a.unlock(); }
                }
            } finally {
                b.unlock();
            }
        }

        public void start() {
            new Thread(this::ab).start();
            new Thread(this::ba).start();
        }
    }

    /** A consumer waiting on a queue no one fills, a waiter on a latch no one counts down. */
    public static class Waits {
        final BlockingQueue<Integer> q = new LinkedBlockingQueue<>();
        final CountDownLatch latch = new CountDownLatch(1);
        int got;

        void consume() throws InterruptedException {
            got = q.take();
        }

        void waitFor() throws InterruptedException {
            latch.await();
        }

        void pollOnce() throws InterruptedException {
            Integer v = q.poll(1, TimeUnit.SECONDS);
            got = v == null ? 0 : v;
        }

        void idle() {
            got = got + 1;
        }

        void viaHelper() throws InterruptedException {
            consume();
        }

        void waitBriefly() throws InterruptedException {
            latch.await(1, TimeUnit.SECONDS);
        }

        // TW1: timed waits in loops that re-test their condition, and one after a loop
        final Object mon = new Object();
        volatile boolean ready;
        volatile boolean done;

        void waitInLoop() throws InterruptedException {
            synchronized (mon) {
                while (!ready) {
                    mon.wait(100);
                }
            }
        }

        void sleepPoll() throws InterruptedException {
            while (!done) {
                Thread.sleep(10);
            }
        }

        void viaTimedHelper() throws InterruptedException {
            sleepPoll();
        }

        void waitInIf() throws InterruptedException {
            if (!ready) {
                latch.await(1, TimeUnit.SECONDS);
            }
        }

        void waitAfterLoop() throws InterruptedException {
            for (int i = 0; i < 3; i++) {
                got = got + i;
            }
            latch.await(1, TimeUnit.SECONDS);
        }

        public void start() {
            new Thread(() -> { try { consume(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { waitFor(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { pollOnce(); } catch (InterruptedException e) { } }).start();
            new Thread(this::idle).start();
            new Thread(() -> { try { viaHelper(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { waitBriefly(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { waitInLoop(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { sleepPoll(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { viaTimedHelper(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { waitAfterLoop(); } catch (InterruptedException e) { } }).start();
            new Thread(() -> { try { waitInIf(); } catch (InterruptedException e) { } }).start();
        }
    }
}
