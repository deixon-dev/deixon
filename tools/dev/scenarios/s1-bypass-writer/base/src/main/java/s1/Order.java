package s1;

import java.util.ArrayList;
import java.util.List;

/** An order. Invoices read total and items, and assume total is the sum of the items' prices. */
public class Order {
    final List<String> items = new ArrayList<>();
    int total;

    public synchronized void addItem(String item, int price) {
        items.add(item);
        total = total + price;
    }

    public synchronized int total() {
        return total;
    }
}
