package pt;

import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/** Tasks scheduled four ways. */
public class Sched {
    final Owner owner = new Owner();
    final Reused reused = new Reused();

    public Sched(ScheduledExecutorService exec) {
        exec.scheduleWithFixedDelay(new Tick(), 1, 1, TimeUnit.SECONDS);       // periodic, a new task: never overlaps
        for (int i = 0; i < 3; i++) {
            exec.schedule(new Once(), i, TimeUnit.SECONDS);                     // one-shot, three objects
        }
        exec.scheduleAtFixedRate(new Poked(), 1, 1, TimeUnit.SECONDS);         // periodic, but its state is also poked
        exec.scheduleWithFixedDelay(new Counts(owner), 1, 1, TimeUnit.SECONDS); // periodic, on another class's state
        exec.scheduleWithFixedDelay(reused, 1, 1, TimeUnit.SECONDS);            // periodic, one object scheduled twice
        exec.scheduleWithFixedDelay(reused, 2, 2, TimeUnit.SECONDS);
    }

    static class Tick implements Runnable {
        long last;

        public void run() {
            long v = last;
            last = v + 1;
        }
    }

    static class Once implements Runnable {
        static long last;

        public void run() {
            long v = last;
            last = v + 1;
        }
    }

    public static class Poked implements Runnable {
        long last;

        public void run() {
            long v = last;
            last = v + 1;
        }

        public void poke() {
            long v = last;
            last = v + 1;
        }
    }

    static class Counts implements Runnable {
        final Owner owner;

        Counts(Owner owner) {
            this.owner = owner;
        }

        public void run() {
            long v = owner.count;
            owner.count = v + 1;
        }
    }

    static class Reused implements Runnable {
        long last;

        public void run() {
            long v = last;
            last = v + 1;
        }
    }

    public static class Owner {
        long count;
    }
}
