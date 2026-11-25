package st;

import java.util.HashMap;
import java.util.Map;

public class Tags {
    private final Map<String, String> tags = new HashMap<>();

    public void tag(String k, String v) {
        tags.put(k, v);
    }
}
