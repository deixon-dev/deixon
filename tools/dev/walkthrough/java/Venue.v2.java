package com.example.tix;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** The venue's layout: every seat is in exactly one section, and sectionOf agrees with seatsIn. */
public class Venue {
    private final Map<String, String> sectionOf = new HashMap<>();
    private final Map<String, Set<String>> seatsIn = new HashMap<>();

    /** Adds a new seat to a section. The seat must not be in the venue yet. */
    public synchronized void addSeat(String seat, String section) {
        seatsIn.computeIfAbsent(section, s -> new HashSet<>()).add(seat);
        sectionOf.put(seat, section);
    }

    /** Moves a seat to another section. */
    public synchronized void moveSeat(String seat, String toSection) {
        String from = sectionOf.get(seat);
        if (from != null) {
            seatsIn.get(from).remove(seat);
        }
        seatsIn.computeIfAbsent(toSection, s -> new HashSet<>()).add(seat);
        sectionOf.put(seat, toSection);
    }

    public synchronized String sectionOf(String seat) {
        return sectionOf.get(seat);
    }

    public synchronized int seatsInSection(String section) {
        return seatsIn.getOrDefault(section, Set.of()).size();
    }
}
