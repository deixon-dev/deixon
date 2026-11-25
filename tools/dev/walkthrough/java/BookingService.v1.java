package com.example.tix;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** Books seats for many customers at once: each request runs on the booking pool. */
public class BookingService {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);
    private final ExecutorService auditor = Executors.newSingleThreadExecutor();
    private final SeatMap seats = new SeatMap();
    private final AuditLog audit = new AuditLog();

    public Future<Boolean> book(String seat, String customer) {
        return pool.submit(() -> {
            boolean ok = seats.reserve(seat, customer);
            auditor.execute(() -> audit.append((ok ? "booked " : "refused ") + seat + " for " + customer));
            return ok;
        });
    }

    public String holderOf(String seat) {
        return seats.holderOf(seat);
    }

    AuditLog audit() {
        return audit;
    }
}
