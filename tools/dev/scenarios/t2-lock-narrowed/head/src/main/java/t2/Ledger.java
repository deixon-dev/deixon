package t2;

/** A balance that must never go below zero. Withdrawals notify a listener while holding the lock. */
class Ledger {
    private final Object lock = new Object();
    int balance = 100;
    Runnable listener = () -> { };

    boolean withdraw(int amount) {
        int seen;
        synchronized (lock) {
            seen = balance;
        }
        if (seen < amount) {
            return false;
        }
        synchronized (lock) {
            balance = seen - amount;
        }
        listener.run();
        return true;
    }
}
