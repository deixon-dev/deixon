package s1;

import java.util.List;

/** New: loads a legacy order's items in bulk. */
public class OrderImport {
    public void load(Order order, List<String> items) {
        order.items.addAll(items);
    }
}
