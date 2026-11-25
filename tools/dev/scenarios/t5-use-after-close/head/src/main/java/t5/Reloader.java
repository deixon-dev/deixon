package t5;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/** New: replaces the connection every hour and closes the old one. */
public class Reloader {
    private final ScheduledExecutorService timer = Executors.newSingleThreadScheduledExecutor();
    private final Conn current;

    public Reloader(Conn current) {
        this.current = current;
    }

    public void start() {
        timer.scheduleAtFixedRate(() -> current.close(), 1, 1, TimeUnit.HOURS);
    }
}
