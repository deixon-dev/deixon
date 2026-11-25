package s4;

/** Ships every order that is not still open. */
public class Fulfillment {
    public void process(Orders orders, String id, Shipper shipper) {
        switch (orders.status.get(id)) {
            case OPEN:
                break;
            default:
                shipper.ship(id);
        }
    }

    public interface Shipper {
        void ship(String id);
    }
}
