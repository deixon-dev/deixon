package dev.example.sched;

import com.acme.spi.DispatchConfig;
import com.acme.spi.WorkQueue;

/** A Thread subclass whose collaborators come from a library missing from the tree. */
class DispatchLoop extends Thread {
    private final Dispatcher owner;
    private final WorkQueue queue;
    private volatile boolean halted;

    DispatchLoop(Dispatcher owner, DispatchConfig config) {
        super("dispatch-loop");
        this.owner = owner;
        this.queue = config.getQueue();
    }

    void halt() {
        halted = true;
    }

    @Override
    public void run() {
        while (!halted && !owner.isClosed()) {
            queue.poll();
        }
    }
}
