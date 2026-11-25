package wp;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public class Periodic {
    private final ScheduledExecutorService ses = Executors.newScheduledThreadPool(4);
    private final CountD c = new CountD();

    public void go() {
        ses.scheduleAtFixedRate(() -> c.bump(), 1, 1, TimeUnit.SECONDS);
    }
}
