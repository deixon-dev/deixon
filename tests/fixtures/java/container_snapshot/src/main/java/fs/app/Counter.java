package fs.app;

/** R-01 fixture control: not a container, no container callers. */
public class Counter {
    private int n;

    public void bump() {
        n = n + 1;
    }

    public void start() {
        new Thread(this::bump).start();
        new Thread(this::bump).start();
    }
}
