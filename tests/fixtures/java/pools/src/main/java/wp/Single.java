package wp;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Single {
    private final ExecutorService pool = Executors.newSingleThreadExecutor();
    private final CountF c = new CountF();

    public void go() {
        pool.submit(() -> c.bump());
    }
}
