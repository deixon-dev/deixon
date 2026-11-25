package s2;

import java.util.HashMap;
import java.util.Map;

/** Signing keys by id. Tokens.verify looks a token's key up here. */
public class KeyStore {
    final Map<String, byte[]> keys = new HashMap<>();

    public synchronized void add(String id, byte[] key) {
        keys.put(id, key);
    }

    public synchronized byte[] get(String id) {
        return keys.get(id);
    }
}
