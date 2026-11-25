package wp;

import java.util.concurrent.ExecutorService;

public class Unknown {
    private final ExecutorService pool;
    private final CountB c = new CountB();

    public Unknown(ExecutorService pool) {
        this.pool = pool;
    }

    public void go() {
        pool.submit(() -> c.bump());
    }
}
