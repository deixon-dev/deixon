package t5;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Client {
    private final ExecutorService senders = Executors.newFixedThreadPool(4);
    private volatile Conn conn = new Conn();

    public void send(String message) {
        senders.submit(() -> {
            Conn c = conn;
            c.send(message);
        });
    }
}
