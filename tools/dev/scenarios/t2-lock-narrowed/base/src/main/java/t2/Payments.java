package t2;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Payments {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);
    private final Ledger ledger = new Ledger();

    public void pay(int amount) {
        pool.submit(() -> ledger.withdraw(amount));
    }
}
