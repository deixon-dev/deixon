module library

sig Book {}
sig Member {}
sig Suspended in Member {}

-- @req R1
sig Loan { book: one Book, member: one Member }

-- @req R2
fact OneLoanPerBook { all b: Book | lone book.b }

-- @req R3
fact LoanLimit { all m: Member | #member.m <= 2 }

-- @req R4
fact SuspendedBorrowNothing { all m: Suspended | no member.m }

run Witness { some Loan and some Suspended } for 3
