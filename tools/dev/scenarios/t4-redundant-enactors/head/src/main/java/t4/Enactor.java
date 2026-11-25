package t4;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Applies each new plan as it arrives, on three workers for availability. */
public class Enactor {
    private final ExecutorService workers = Executors.newFixedThreadPool(3);
    private final Dns dns = new Dns();

    public void onPlan(int generation) {
        workers.submit(() -> dns.apply(generation));
    }
}
