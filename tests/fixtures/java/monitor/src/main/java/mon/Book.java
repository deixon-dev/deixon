package mon;

import java.util.HashMap;
import java.util.Map;

public class Book {
    private final Map<String, String> holder = new HashMap<>();

    public synchronized boolean reserve(String seat, String customer) {
        if (holder.containsKey(seat)) {
            return false;
        }
        holder.put(seat, customer);
        return true;
    }

    public void force(String seat, String customer) {
        holder.put(seat, customer);
    }

    public static synchronized String version() {
        return "1";
    }
}
