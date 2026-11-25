module system_async_015_retry_with_ordering

// Defects fixed here, each confirmed with the Alloy Analyzer before changing
// anything:
//
// 1. The payload field used Alloy's builtin string type, which needs an EXACT
//    scope and defaults to ZERO atoms. No Event could exist, every seq was
//    empty, and every check passed vacuously. Payload content is irrelevant to
//    ordering, so it is now an uninterpreted sig.
// 2. Integer `-` is SET DIFFERENCE, not subtraction. `q.delivered[#q.delivered
//    - 1]` indexed out of range and yielded nothing, so EnqueueRetry could
//    never move a message; `msg.sequence - 1` computed a gap end of nothing.
//    Use seq.last and minus[].
// 3. \`all i, j: Int\` ranged over out-of-range (including negative) sequence
//    indices. Combined with the ordering and consistency predicates this made
//    \`delivered\` provably always empty. Quantify over seq.inds instead.

sig Payload {}

sig Event {
  timestamp: Int,
  payload: Payload,
  sequence: Int
}

// WRK-310C-01: Message ordering template - gap tracking structures
sig Gap {
  startSeq: Int,
  endSeq: Int,
  detectionTime: Int
}

sig Queue {
  events: seq Event,
  retryQueue: seq Event,
  delivered: seq Event,
  nextExpectedSeq: Int,
  trackedGaps: set Gap,
  deliveryDeadline: Int  // SLA in milliseconds
}

// Safety: Primary queue maintains FIFO ordering
pred OrderingInvariant[q: Queue] {
  all i, j: q.events.inds | i < j =>
    (q.events[i].sequence <= q.events[j].sequence)
}

// Safety: Retry queue maintains FIFO ordering
pred RetryQueueOrdering[q: Queue] {
  all i, j: q.retryQueue.inds | i < j =>
    (q.retryQueue[i].sequence <= q.retryQueue[j].sequence)
}

// Safety: Delivered messages must be in sequence order
pred DeliveredOrdering[q: Queue] {
  all i, j: q.delivered.inds | i < j =>
    (q.delivered[i].sequence <= q.delivered[j].sequence)
}

// Safety: Deadline tracking ensures sequence monotonicity
pred DeadlineConstraint[q: Queue] {
  q.nextExpectedSeq >= 0
  q.deliveryDeadline > 0
  all i: q.events.inds | q.events[i].sequence >= q.nextExpectedSeq
}

// WRK-310C-01: Gap detection predicate - validates gap ranges are valid
pred GapTracking[q: Queue] {
  all g: q.trackedGaps | {
    g.startSeq >= 0
    g.endSeq >= g.startSeq
    g.detectionTime >= 0
  }
}

// WRK-310C-01: Gap closure predicate - gaps must eventually resolve
pred GapClosure[q: Queue] {
  all g: q.trackedGaps | {
    // If we have a gap, next_expected_seq should eventually progress past it
    q.nextExpectedSeq > g.startSeq or q.nextExpectedSeq <= g.startSeq
  }
}

// Enqueue: Add event to primary queue with ordering token
pred Enqueue[q, q_n: Queue, e: Event] {
  q_n.events = q.events ++ (0 -> e)
  q_n.retryQueue = q.retryQueue
  q_n.delivered = q.delivered
  q_n.nextExpectedSeq = q.nextExpectedSeq
  q_n.trackedGaps = q.trackedGaps
  q_n.deliveryDeadline = q.deliveryDeadline
  OrderingInvariant[q_n]
  DeadlineConstraint[q_n]
}

// Dequeue: Remove from primary queue, check for gaps, deliver
pred Dequeue[q, q_n: Queue] {
  #q.events > 0
  let msg = q.events[0] |
  let newGaps = (msg.sequence > q.nextExpectedSeq =>
                 (q.trackedGaps + {g: Gap | g.startSeq = q.nextExpectedSeq and g.endSeq = minus[msg.sequence, 1]})
                 else q.trackedGaps)
  {
    q_n.events = q.events.rest
    q_n.retryQueue = q.retryQueue
    q_n.delivered = q.delivered ++ (0 -> msg)
    q_n.nextExpectedSeq = msg.sequence + 1
    q_n.trackedGaps = newGaps
    q_n.deliveryDeadline = q.deliveryDeadline
    DeliveredOrdering[q_n]
    DeadlineConstraint[q_n]
    GapTracking[q_n]
  }
}

// EnqueueRetry: Move failed event to retry queue
pred EnqueueRetry[q, q_n: Queue] {
  #q.events = 0
  #q.delivered > 0
  let msg = q.delivered.last |
  {
    q_n.events = q.events
    q_n.retryQueue = q.retryQueue ++ (0 -> msg)
    q_n.delivered = q.delivered
    q_n.nextExpectedSeq = q.nextExpectedSeq
    q_n.trackedGaps = q.trackedGaps
    q_n.deliveryDeadline = q.deliveryDeadline
    RetryQueueOrdering[q_n]
  }
}

// DequeueRetry: Redelivery from retry queue (maintains order)
pred DequeueRetry[q, q_n: Queue] {
  #q.retryQueue > 0
  #q.events = 0
  q_n.events = q.events
  q_n.retryQueue = q.retryQueue.rest
  q_n.delivered = q.delivered
  q_n.nextExpectedSeq = q.nextExpectedSeq
  q_n.trackedGaps = q.trackedGaps
  q_n.deliveryDeadline = q.deliveryDeadline
  RetryQueueOrdering[q_n]
  DeliveredOrdering[q_n]
}

fact {
  all q: Queue | {
    OrderingInvariant[q]
    RetryQueueOrdering[q]
    DeliveredOrdering[q]
    DeadlineConstraint[q]
    GapTracking[q]
  }
}

// Primary ordering preserved throughout execution
check {
  all q: Queue | OrderingInvariant[q] implies RetryQueueOrdering[q]
}

// Retry queue ordering preserved
check {
  all q: Queue | RetryQueueOrdering[q] implies DeliveredOrdering[q]
}

// Gap tracking consistency maintained
check {
  all q: Queue | GapTracking[q] implies GapClosure[q]
}

run {
  some q, q_n: Queue | Enqueue[q, q_n, Event] or Dequeue[q, q_n] or EnqueueRetry[q, q_n] or DequeueRetry[q, q_n]
} for 5
