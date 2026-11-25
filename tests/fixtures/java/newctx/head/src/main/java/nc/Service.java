package nc;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Service {
    private final ExecutorService one = Executors.newSingleThreadExecutor();
    private final Counter c = new Counter();

    public void go() {
        one.execute(() -> c.bump());
    }

    Counter counter() {
        return c;
    }
}
