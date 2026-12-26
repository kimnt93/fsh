---------------------------- MODULE LeasesRules ----------------------------
(* What the leases of the queue and of the contents promise: issue 14, rules *)
(* QUE-R1 to QUE-R5. Statements only.                                        *)
EXTENDS Leases

(* QUE-R1: handed out only while it waits and is due, or after its lease has ended. *)
QUE_R1 == [][\A i \in Items : number'[i] # number[i] =>
               state[i] = "waiting" \/ (state[i] = "working" /\ ended[i])]_vars

(* QUE-R1, what it is for: never two that may work on one item. *)
QUE_R1_ONE == \A p, q \in live : p[2] = q[2] => p[1] = q[1]

(* QUE-R2: whatever a lease changed, it was the newest one. *)
QUE_R2 == \A i \in Items : by[i] \in {0, number[i]}

(* QUE-R3: at most Most hand-outs, and no other end than `failed` after them. *)
QUE_R3 == \A i \in Items : count[i] <= Most
QUE_R3_LISTED == \A i \in Items : result[i] = "given up" => state[i] # "working"

(* QUE-R4: every item ends, whoever crashes, and whatever is set by hand. *)
QUE_R4 == \A i \in Items : []<>(state[i] \in Final)

(* QUE-R5: a lease finishes its item once. *)
QUE_R5 == \A i \in Items : finishes[i] <= 1
=============================================================================
