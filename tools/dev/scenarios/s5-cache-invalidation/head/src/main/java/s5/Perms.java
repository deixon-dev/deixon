package s5;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Grants, and a cache that authorize reads. */
public class Perms {
    final Map<String, Set<String>> granted = new HashMap<>();
    final Map<String, Set<String>> cached = new HashMap<>();

    public synchronized void grant(String user, String perm) {
        granted.computeIfAbsent(user, u -> new HashSet<>()).add(perm);
        cached.computeIfAbsent(user, u -> new HashSet<>()).add(perm);
    }

    public synchronized void revoke(String user, String perm) {
        granted.getOrDefault(user, new HashSet<>()).remove(perm);
    }

    public synchronized boolean authorize(String user, String perm) {
        return cached.getOrDefault(user, Set.of()).contains(perm);
    }
}
