package wp;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

class Once {
    private final ExecutorService pool = Executors.newFixedThreadPool(4);
    private final CountE c = new CountE();

    Once() {
        pool.submit(() -> c.bump());
    }
}
