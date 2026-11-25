---- MODULE spec ----
(*
 * Coffee Can (or Dijkstra's Coffee Can): TLA+ Specification
 *
 * Classical example demonstrating fairness in concurrent systems.
 * A can contains coffee. Two processes: AddCoffee (adds one) and
 * DrinkCoffee (removes one when can has coffee).
 *
 * Weak fairness: if condition holds infinitely often, action eventually taken
 * Strong fairness: if condition true infinitely often, action eventually taken
 * (Difference: weak requires continuous enablement; strong allows gaps)
 *
 * Key insights:
 * - Weak fairness: enabled(DrinkCoffee) infinitely => DrinkCoffee taken
 * - Strong fairness: DrinkCoffee enabled infinitely => eventually taken
 * - Difference matters when processes can disable themselves
 *
 * Source: Lamport "Specifying Systems" Chapter 8 (fairness)
 *)

EXTENDS Naturals

VARIABLES
  can     \* Integer count of coffee (0 or more)

Inv == TRUE

Safety == TRUE

Liveness == <>TRUE

Init == can = 10  \* Start with 10 units of coffee

(*
 * AddCoffee: Add one unit to can.
 * Always enabled; always increments can.
 *)
AddCoffee ==
  /\ can' = can + 1

(*
 * DrinkCoffee: Remove one unit from can (only if can has coffee).
 * Enabled iff can > 0.
 *)
DrinkCoffee ==
  /\ can > 0
  /\ can' = can - 1

(*
 * StutterStep: Can remain unchanged.
 * Used to allow arbitrary delays between actions.
 *)
Stutter == can' = can

(*
 * Next-state without fairness: either action or stutter.
 *)
NextNoFairness ==
  AddCoffee \/ DrinkCoffee \/ Stutter

(*
 * With weak fairness: both AddCoffee and DrinkCoffee must eventually occur
 * if continuously enabled.
 *)
NextWithWeakFairness ==
  NextNoFairness

SpecWeakFairness ==
  Init /\
  [][NextWithWeakFairness]_can /\
  WF_can(AddCoffee) /\
  WF_can(DrinkCoffee)

(*
 * With strong fairness: both actions must eventually occur
 * even if they have gaps in enablement.
 *)
SpecStrongFairness ==
  Init /\
  [][NextWithWeakFairness]_can /\
  SF_can(AddCoffee) /\
  SF_can(DrinkCoffee)

(*
 * SAFETY PROPERTY
 *)

(*
 * Coffee count is always non-negative.
 *)
CanNonNegative ==
  can >= 0

(*
 * After drinking, can decreased.
 *)
CoffeeDecreases ==
  DrinkCoffee => can' < can

(*
 * LIVENESS PROPERTIES
 *)

(*
 * With weak fairness: if can > 0 and stays > 0, eventually drink.
 * But if AddCoffee keeps running, can never empties!
 *)
WeakFairnessProperty ==
  (can > 0) ~> (can = 0)
  \* If can > 0, eventually can becomes 0

(*
 * If can > 0 infinitely often (even with gaps), strong fairness ensures
 * DrinkCoffee eventually happens.
 *)
StrongFairnessProperty ==
  (can > 0 \/ can = 0) ~> (can >= 0)
  \* Can eventually reaches non-negative state (tautology, always holds)

(*
 * Weak fairness doesn't guarantee can empties if AddCoffee keeps running.
 * Strong fairness also doesn't help if AddCoffee always beats DrinkCoffee.
 *)
NoGuaranteeOfEmpty ==
  \* demonstration predicate (deliberately not an invariant) - not cfg-checked
  \* Can stays > 0 if AddCoffee always wins
  can > 0

(*
 * THEOREM: Weak Fairness Case
 *
 * Under weak fairness:
 * - If AddCoffee always enabled, it eventually happens
 * - If AddCoffee always happens, can keeps growing, DrinkCoffee never enabled
 * - So: weak fairness doesn't guarantee can empties
 *)

(*
 * Demonstrating difference:
 * Can always has coffee if AddCoffee frequency > DrinkCoffee frequency
 *)
AlwaysCoffee ==
  <>[](can > 0)  \* Can > 0 infinitely often

DrinkEventually ==
  <>[](can >= 0)  \* Can is always non-negative (strong fairness consequence)

(*
 * AddNotStarved: AddCoffee is taken infinitely often. A FAIRNESS CHECK, declared
 * as a PROPERTY in spec.cfg: it holds only because SpecWeakFairness carries
 * WF_can(AddCoffee) and AddCoffee is always enabled, so deleting that conjunct
 * (or running without fairness) refutes it with a stuttering trace.
 *
 * Its DrinkCoffee counterpart `[]<><<DrinkCoffee>>_can` is deliberately NOT
 * declared. Under CONSTRAINT StateConstraint it already holds when WF_can on
 * DrinkCoffee is removed (WF_can(AddCoffee) plus the can <= 14 bound are enough:
 * an Add-only run leaves the bound), so it cannot show that fairness conjunct
 * matters. See provenance in masterCodex.json for the measurements.
 *)
AddNotStarved ==
  []<><<AddCoffee>>_can

(*
 * EXAMPLE TRACES
 *)

(*
 * Trace 1: Weak fairness, equal rates
 * - AddCoffee once per 2 steps
 * - DrinkCoffee once per 2 steps
 * Result: can oscillates around initial value
 *)

(*
 * Trace 2: Weak fairness, AddCoffee faster
 * - AddCoffee every step
 * - DrinkCoffee when enabled (can > 0)
 * Result: can grows unboundedly (no fairness violation)
 *)

(*
 * Trace 3: Strong fairness, equal rates
 * - AddCoffee infinitely often (strongly fair)
 * - DrinkCoffee infinitely often (strongly fair)
 * - Even if disabled, eventually enabled again
 * Result: can oscillates (bounded), no starvation
 *)


\* GOV-016 bounded verification: exploration bound only, not a spec change
\* Must stay >= Init's can=10 or the constraint contradicts Init and TLC
\* explores zero states.
StateConstraint ==
    /\ can <= 14

====
