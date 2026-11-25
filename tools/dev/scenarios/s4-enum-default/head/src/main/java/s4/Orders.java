package s4;

import java.util.HashMap;
import java.util.Map;

public class Orders {
    final Map<String, Status> status = new HashMap<>();

    public synchronized void pay(String id) {
        status.put(id, Status.PAID);
    }

    public synchronized void refund(String id) {
        status.put(id, Status.REFUNDED);
    }
}
