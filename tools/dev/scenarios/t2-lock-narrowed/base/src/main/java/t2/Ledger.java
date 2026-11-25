package t2;

/** A balance that must never go below zero. Withdrawals notify a listener while holding the lock. */
class Ledger {
    private final Object lock = new Object();
    int balance = 100;
    Runnable listener = () -> { };

    boolean withdraw(int amount) {
        synchronized (lock) {
            if (balance < amount) {
                return false;
            }
            balance = balance - amount;
            listener.run();
            return true;
        }
    }
}
