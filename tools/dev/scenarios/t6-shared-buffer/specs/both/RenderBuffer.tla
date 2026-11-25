---- MODULE RenderBuffer ----
\* @origin agent
\* render resets length, adds its text's length, and returns it. Two requests render texts of length 1 and 2.
\* Property: each render returns its own text's length.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t6.Renderer.length
    length,
    \* @origin agent
    \* @ghost
    \* what each render returned
    result,
    pc

\* @origin agent
Reqs == {1, 2}

vars == <<length, result, pc>>

\* @origin agent
TypeOK == length \in 0..3 /\ result \in [Reqs -> 0..3] /\ pc \in [Reqs -> {"reset", "add", "done"}]

\* @origin agent
Init == length = 0 /\ result = [r \in Reqs |-> 0] /\ pc = [r \in Reqs |-> "reset"]

\* @origin agent
\* @code t6.Renderer.render
\* @at src/main/java/t6/Renderer.java: length = 0; within Renderer.render
Reset(r) == pc[r] = "reset" /\ length' = 0 /\ pc' = [pc EXCEPT ![r] = "add"] /\ UNCHANGED result

\* @origin agent
\* @code t6.Renderer.render
\* @at src/main/java/t6/Renderer.java: length = length + text.length(); within Renderer.render
Add(r) == pc[r] = "add" /\ length' = length + r /\ result' = [result EXCEPT ![r] = length + r]
          /\ pc' = [pc EXCEPT ![r] = "done"]

\* @origin agent
Done == (\A r \in Reqs : pc[r] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E r \in Reqs : Reset(r) \/ Add(r)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* Each render returns its own text's length.
OwnLength == \A r \in Reqs : pc[r] = "done" => result[r] = r
====
