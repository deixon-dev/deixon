package rq;

public class RetryQueue {
    static final long MAX_DELAY_MS = 60_000;

    public static class Job {
        long availableAtMs;
        int attempts;
    }

    void fail(Job job) {
        long delay = Math.min(MAX_DELAY_MS, 1000L << job.attempts);
        job.availableAtMs = System.currentTimeMillis() + delay;
    }

    void stamp(Job job, long now) {
        job.availableAtMs = now;
    }

    void failJittered(Job job, java.util.Random rng) {
        long delay = Math.min(MAX_DELAY_MS, 1000L << job.attempts) + rng.nextInt(1000);
        job.availableAtMs = System.currentTimeMillis() + delay;
    }

    int clamp(int v) {
        return Math.min(10, v);
    }
}
