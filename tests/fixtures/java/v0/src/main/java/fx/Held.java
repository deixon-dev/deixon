package fx;

/** Confirmation fixtures. */
public class Held {
    /** both writers are entered with m held: a pause of one cannot be interrupted by the other */
    public static class Both {
        private final Object m = new Object();
        private int x;

        public void start() {
            new Thread(() -> {
                synchronized (m) {
                    bump();
                }
            }).start();
        }

        public void run() {
            synchronized (m) {
                drop();
            }
        }

        private void bump() {
            x = x + 1;
        }

        private void drop() {
            x = x - 1;
        }
    }

    /** a call chain: a() reaches c() through b() */
    public static class Chain {
        private int y;

        public void a() {
            b();
        }

        private void b() {
            c();
        }

        void c() {
            y = 1;
        }
    }

    /** M covers only part of each function: located steps decide what whole functions cannot */
    public static class Partial {
        private final Object m = new Object();
        private int x;
        private int y;

        public void start() {
            new Thread(() -> {
                x = 1;
                synchronized (m) {
                    y = 1;
                }
                y = 3;
            }).start();
        }

        public void work() {
            x = 2;
            synchronized (m) {
                y = 2;
            }
            y = 4;
        }
    }
}
