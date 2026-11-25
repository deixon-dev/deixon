package t6;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Pages {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);

    public void serve(String text) {
        pool.submit(() -> new Renderer().render(text));
    }
}
