package com.example.tix;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** Refunds tickets, several at once, and records each refund in the booking service's audit log. */
public class RefundService {
    private final ExecutorService refunds = Executors.newFixedThreadPool(4);
    private final AuditLog audit;

    public RefundService(BookingService bookings) {
        this.audit = bookings.audit();
    }

    public Future<?> refund(String seat, String customer) {
        return refunds.submit(() -> audit.append("refunded " + seat + " for " + customer));
    }
}
