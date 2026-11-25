package dev.example.sched;

import com.acme.spi.DispatchConfig;
import com.acme.spi.TaskRunner;

/** Owns one dispatch loop, built in the constructor and handed to an executor whose types are not in this tree. */
public class Dispatcher {
    private final DispatchLoop loop;
    private volatile boolean closed;

    public Dispatcher(DispatchConfig config) {
        this.loop = new DispatchLoop(this, config);
        TaskRunner runner = config.getRunner();
        runner.execute(this.loop);
    }

    boolean isClosed() {
        return closed;
    }

    public void close() {
        closed = true;
        loop.halt();
    }
}
