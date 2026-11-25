package wp;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Sized {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);
    private final CountA c = new CountA();

    public void go() {
        pool.submit(() -> c.bump());
    }
}
