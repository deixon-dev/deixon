package nc;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Extra {
    private final ExecutorService pool = Executors.newFixedThreadPool(4);
    private final Counter c;

    public Extra(Service s) {
        this.c = s.counter();
    }

    public void more() {
        pool.submit(() -> c.bump());
    }
}
