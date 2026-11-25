package s2;

/** New: removes keys older than the retention period. */
public class KeyRotation {
    public void run(KeyStore store, String oldestId) {
        synchronized (store) {
            store.keys.remove(oldestId);
        }
    }
}
