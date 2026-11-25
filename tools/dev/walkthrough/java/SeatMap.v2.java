package com.example.tix;

import java.util.HashMap;
import java.util.Map;

/** Which customer holds each seat. */
class SeatMap {
    private final Map<String, String> holder = new HashMap<>();

    /** Gives the seat to the customer if it is free; true when it did. */
    synchronized boolean reserve(String seat, String customer) {
        if (holder.containsKey(seat)) {
            return false;
        }
        holder.put(seat, customer);
        return true;
    }

    synchronized String holderOf(String seat) {
        return holder.get(seat);
    }
}
