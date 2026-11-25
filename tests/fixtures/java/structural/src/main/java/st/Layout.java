package st;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

public class Layout {
    private final Map<String, String> sectionOf = new HashMap<>();
    private final Map<String, Set<String>> seatsIn = new HashMap<>();

    public void addSeat(String seat, String section) {
        sectionOf.put(seat, section);
        seatsIn.computeIfAbsent(section, k -> new HashSet<>()).add(seat);
    }
}
