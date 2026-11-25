package t1;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public class Scheduler {
    private final ScheduledExecutorService jobs = Executors.newSingleThreadScheduledExecutor();
    private final Settings settings = new Settings();

    public void start() {
        jobs.scheduleWithFixedDelay(() -> settings.get("refresh.interval"), 0, 60, TimeUnit.SECONDS);
    }

    Settings settings() {
        return settings;
    }
}
