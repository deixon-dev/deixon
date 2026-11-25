package t1;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** New: serves requests on its own pool, reading the scheduler's settings. */
public class WebHandler {
    private final ExecutorService web = Executors.newFixedThreadPool(8);
    private final Settings settings;

    public WebHandler(Scheduler scheduler) {
        this.settings = scheduler.settings();
    }

    public void handle(String key) {
        web.submit(() -> settings.get(key));
    }
}
