# Requirements: invoice total calculator

R1. The user provides an invoice as input.
R2. Every line amount is a positive number of cents, at most 20.
R3. Every line states its amount.
R4. An invoice lists exactly one line.
R5. A total never exceeds the sum of the line amounts.
R6. The calculator outputs a total for every valid invoice, or an error.
R7. A lone line of 12 may total 12.
R8. A line of 20 (the maximum) is a valid amount.
R9. If an invoice's total is over 20, the calculator reports an error instead of a total
    (e.g. a lone line of 21).
R10. The input lists lines; anything else (empty input, a line with no amount, or an
    unknown line kind) is malformed and reports an error.
R11. A lone line is a valid invoice.
