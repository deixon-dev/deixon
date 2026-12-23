package fx;

/** Opposite-order shape: two monitors taken in opposite orders. */
public class Orders {
    private final Object first = new Object();
    private final Object second = new Object();
    int count;

    void forward() {
        synchronized (first) {
            synchronized (second) {
                count++;
            }
        }
    }

    void backward() {
        synchronized (second) {
            synchronized (first) {
                count--;
            }
        }
    }

    public void start() {
        new Thread(this::forward).start();
        new Thread(this::backward).start();
    }
}
