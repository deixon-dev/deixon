module invoicing

-- @req R2
-- @req R3
sig Line { amount: Int } { amount > 0 and amount <= 20 }

abstract sig Outcome {}
sig Total extends Outcome { cents: Int }
one sig Err extends Outcome {}

abstract sig Invoice { outcome: one Outcome }

-- @req R1
sig Valid extends Invoice { lines: some Line }

-- @req R10
sig Malformed extends Invoice {}

-- @req R1
-- @req R10
fact InvoiceOutcome {
  all i: Valid | i.outcome in Total or i.outcome in Err
  all i: Malformed | i.outcome in Err
}

-- @req R5
fact TotalBounded {
  all i: Valid | i.outcome in Total => i.outcome.cents <= sum[i.lines.amount]
}

-- @req R12
fun downToDollars[c: Int]: Int {
  div[c, 100]
}

-- @req R6
-- @req R9
fact Totals {
  all i: Valid | i.outcome in Total => i.outcome.cents >= 0
  all i: Valid | sum[i.lines.amount] > 20 => i.outcome in Err
}

-- @req R9
assert OverBudgetErrors {
  all i: Valid | 20 < sum[i.lines.amount] => i.outcome in Err
}
check OverBudgetErrors for 5 but 8 Int

-- @req R4
-- @req R9
-- witness for "lines of 12 and 15": two lines whose amounts sum past the budget
run OverBudgetReachable {
  some i: Valid, a, b: Line | a in i.lines and b in i.lines and a.amount = 12 and b.amount = 15
} for 5 but 8 Int

-- @req R12
assert RoundDownExample {
  downToDollars[120] = 1
}
check RoundDownExample for 5 but 8 Int

-- @req R12
assert RoundZeroExample {
  downToDollars[99] = 0
}
check RoundZeroExample for 5 but 8 Int

-- @req R7
run SingleLineTotals {
  some i: Valid, l: Line, t: Total | i.lines = l and l.amount = 12 and i.outcome = t and t.cents = 12
} for 5 but 8 Int

-- @req R8
run HighLineAllowed {
  some l: Line | l.amount = 20
} for 5 but 8 Int

-- witness: the model's core sigs are satisfiable together
run Witness {
  some i: Valid, l: Line | l in i.lines
} for 5 but 8 Int

-- @req R11
run SingleLineFiled {
  some i: Valid | one i.lines
} for 5 but 8 Int
