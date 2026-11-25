package wp;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Assigned {
    private ExecutorService pool;
    private final CountG c = new CountG();

    public Assigned() {
        pool = Executors.newFixedThreadPool(3);
    }

    public void go() {
        pool.submit(() -> c.bump());
    }
}
