package fx;

/** Keep-all shape: a subclass reads the base field; the read is kept, never resolved away. */
public class Inherit {
    public static class Base {
        protected int quota;

        public void refill() {
            quota = 10;
        }

        public void launch() {
            new Thread(this::refill).start();
        }
    }

    public static class Sub extends Base {
        public int remaining() {
            return quota;
        }
    }
}
