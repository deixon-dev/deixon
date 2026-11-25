package s3;

import java.util.HashMap;
import java.util.Map;

/** Users by id, with a by-name index that login uses. */
public class Users {
    final Map<String, String> nameOf = new HashMap<>();
    final Map<String, String> byName = new HashMap<>();

    public synchronized void register(String id, String name) {
        nameOf.put(id, name);
        byName.put(name, id);
    }

    public synchronized void rename(String id, String name) {
        nameOf.put(id, name);
    }

    public synchronized String login(String name) {
        return byName.get(name);
    }
}
