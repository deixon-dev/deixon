package fx;

/** An anonymous class's close() is a synthetic method, not an operation F4 asks about. */
public class Waits {
    public java.io.Closeable make() {
        return new java.io.Closeable() {
            public void close() {
            }
        };
    }

    public void shutdown() {
    }
}
