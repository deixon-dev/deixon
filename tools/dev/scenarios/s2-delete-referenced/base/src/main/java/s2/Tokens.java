package s2;

import java.util.HashMap;
import java.util.Map;

/** Issues tokens signed with a key from the store, and verifies them later. */
public class Tokens {
    final KeyStore store;
    final Map<String, String> keyOf = new HashMap<>();

    public Tokens(KeyStore store) {
        this.store = store;
    }

    public synchronized void issue(String token, String keyId) {
        keyOf.put(token, keyId);
    }

    public synchronized boolean verify(String token) {
        return store.get(keyOf.get(token)) != null;
    }
}
