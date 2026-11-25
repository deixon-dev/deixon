package wp;

import java.util.concurrent.CompletableFuture;

public class Common {
    private final CountC c = new CountC();

    public void go() {
        CompletableFuture.runAsync(() -> c.bump());
    }
}
