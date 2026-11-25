------------------------------- MODULE PaymentsMod -------------------------------
\* Module spec of payments (partial): the gateway call may fail and is retried.
EXTENDS Naturals

CONSTANTS OrderIds, MaxAttempts

VARIABLES status, checked, charged, attempts

vars == <<status, checked, charged, attempts>>

TypeOK == /\ status \in [OrderIds -> {"reserved", "cancelled", "paid"}]
          /\ checked \subseteq OrderIds
          /\ charged \subseteq OrderIds
          /\ attempts \in [OrderIds -> 0..MaxAttempts]

Init == /\ status = [o \in OrderIds |-> "reserved"]
        /\ checked = {}
        /\ charged = {}
        /\ attempts = [o \in OrderIds |-> 0]

\* @code payments.charge
Check(o) == /\ status[o] = "reserved"
            /\ o \notin checked
            /\ checked' = checked \cup {o}
            /\ UNCHANGED <<status, charged, attempts>>

\* @code payments.charge
\* @bound MaxAttempts attempts
GatewayFails(o) == /\ o \in checked
                   /\ o \notin charged
                   /\ attempts[o] < MaxAttempts
                   /\ attempts' = [attempts EXCEPT ![o] = @ + 1]
                   /\ UNCHANGED <<status, checked, charged>>

\* @code payments.charge
Charge(o) == /\ o \in checked
             /\ o \notin charged
             /\ charged' = charged \cup {o}
             /\ status' = [status EXCEPT ![o] = "paid"]
             /\ UNCHANGED <<checked, attempts>>

\* @saturation
Done == /\ \A o \in OrderIds : o \in charged
        /\ UNCHANGED vars

Next == \/ \E o \in OrderIds : Check(o) \/ GatewayFails(o) \/ Charge(o)
        \/ Done

Spec == Init /\ [][Next]_vars

ChargedWereChecked == charged \subseteq checked
=============================================================================
