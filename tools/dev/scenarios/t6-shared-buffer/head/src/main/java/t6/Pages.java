package t6;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Pages {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);
    private final Renderer renderer = new Renderer();

    public void serve(String text) {
        pool.submit(() -> renderer.render(text));
    }
}
