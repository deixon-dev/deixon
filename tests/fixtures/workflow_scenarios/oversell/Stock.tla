---- MODULE Stock ----
EXTENDS Integers

CONSTANT InitialStock, MaxTotal

VARIABLES
    \* @code shop.Stock.stock
    stock,
    \* @ghost
    sold

vars == <<stock, sold>>

TypeOK == stock \in 0..InitialStock /\ sold \in 0..MaxTotal

Init == stock = InitialStock /\ sold = 0

\* @req R1
\* @local: a reserve touches only the stockroom
\* @code shop.Stock.reserve
\* @at shop.py: row = self.stock within Stock.reserve
\* @at shop.py: self.stock = row - n within Stock.reserve
Reserve(n) == stock >= n /\ sold + n <= MaxTotal /\ stock' = stock - n /\ sold' = sold + n

\* @req R3
\* @local: a query only reads the stock level
\* @code shop.Stock.query
\* @at shop.py: return self.stock within Stock.query
Query == stock >= 0 /\ UNCHANGED vars

\* The stock plus the total reserved always equals the initial stock.
\* @req R1 R2 R3
NoOversell == stock + sold = InitialStock

\* Liveness is out of scope for this spec; the drift check reports it
\* not checked rather than judging it.
StockBounded == [](stock <= InitialStock)

\* @inputs none: the stockroom is closed; nothing comes from outside
Next == (\E n \in 1..2 : Reserve(n)) \/ Query
Spec == Init /\ [][Next]_vars
====
