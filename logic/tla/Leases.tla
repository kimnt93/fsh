------------------------------- MODULE Leases -------------------------------
(* The model of the leases in fsh/core/runs.py, for the queue and for the    *)
(* contents: workers ask for an item, write, finish it, crash, or come back  *)
(* after their lease has ended. A worker is one run. One action is one       *)
(* transaction. A worker that has crashed starts again as a new run and      *)
(* remembers nothing. Time is no number here: a lease may end at any moment. *)
(* That it ends 30 minutes after the last write and not a second earlier,    *)
(* and what a wrong clock does, is in the property tests.                    *)
EXTENDS Naturals

CONSTANTS
  Workers, Items,
  Most,         \* runs.py:HAND_OUTS
  Hands,        \* how often somebody sets an item by hand
  Writes,       \* writes of one lease, beside its finish
  Wait,         \* the protections, TRUE is the code: a lease keeps others away until it ends,
  Fence,        \*   only the newest lease changes an item,
  Limit,        \*   hand-outs are counted and limited,
  Ends,         \*   a lease ends by itself,
  Once          \*   a lease that has finished is not finished again

VARIABLES
  state,        \* item -> waiting, later (not due yet), working, done, failed, skipped
  number,       \* item -> the number of its newest lease, 0: none yet
  count,        \* item -> hand-outs since the count began
  result,       \* item -> what ended the newest lease, "": nothing yet
  ended,        \* item -> its lease has reached its end
  writes,       \* item -> writes of the newest lease
  mine,         \* worker -> item -> the number of the lease it was given, 0: none
  crashed,      \* the workers that have crashed; each does so once
  hands,        \* how often an item was set by hand
  live,         \* what is really so: <<worker, item>>, the worker may work on it
  by,           \* item -> the lease that changed it last, 0: none since the last hand-out
  finishes      \* item -> how often the newest lease has finished it

vars == <<state, number, count, result, ended, writes, mine, crashed, hands, live, by, finishes>>

Final == {"done", "failed", "skipped"}
Results == {"done", "failed", "skipped", "pending", "deferred"}
After(r) == CASE r = "pending" -> "waiting" [] r = "deferred" -> "later" [] OTHER -> r
Others(i) == {p \in live : p[2] # i}

Init ==
  /\ state = [i \in Items |-> "waiting"]
  /\ number = [i \in Items |-> 0] /\ count = [i \in Items |-> 0]
  /\ result = [i \in Items |-> ""] /\ ended = [i \in Items |-> FALSE]
  /\ writes = [i \in Items |-> 0]
  /\ mine = [w \in Workers |-> [i \in Items |-> 0]]
  /\ crashed = {} /\ hands = 0 /\ live = {}
  /\ by = [i \in Items |-> 0] /\ finishes = [i \in Items |-> 0]

(* runs.py:ask, called by queue.next_items and content.claim_content *)
Free(i) == state[i] = "waiting" \/ (state[i] = "working" /\ (ended[i] \/ ~Wait))
Spent(i) == Limit /\ count[i] >= Most

HandOut(w, i) ==
  /\ Free(i) /\ ~Spent(i)
  /\ state' = [state EXCEPT ![i] = "working"]
  /\ number' = [number EXCEPT ![i] = @ + 1]
  /\ count' = [count EXCEPT ![i] = @ + 1]
  /\ result' = [result EXCEPT ![i] = ""]
  /\ ended' = [ended EXCEPT ![i] = FALSE]
  /\ writes' = [writes EXCEPT ![i] = 0]
  /\ mine' = [mine EXCEPT ![w][i] = number[i] + 1]
  /\ live' = live \cup {<<w, i>>}
  /\ by' = [by EXCEPT ![i] = 0]
  /\ finishes' = [finishes EXCEPT ![i] = 0]
  /\ UNCHANGED <<crashed, hands>>

GiveUp(i) ==
  /\ Free(i) /\ Spent(i)
  /\ state' = [state EXCEPT ![i] = "failed"]
  /\ result' = [result EXCEPT ![i] = IF state[i] = "working" THEN "given up" ELSE @]
  /\ UNCHANGED <<number, count, ended, writes, mine, crashed, hands, live, by, finishes>>

Held(i) == ~Free(i) /\ UNCHANGED vars

(* runs.py:speak. The call names its lease, or its run held it. *)
Holds(w, i) == mine[w][i] # 0 /\ (~Fence \/ mine[w][i] = number[i])
Open(i) == result[i] = ""

(* runs.py:renew: a write of the holder, a checkpoint, a claim again *)
Renew(w, i) ==
  /\ Holds(w, i) /\ Open(i) /\ writes[i] < Writes
  /\ ended' = [ended EXCEPT ![i] = FALSE]
  /\ writes' = [writes EXCEPT ![i] = @ + 1]
  /\ live' = live \cup {<<w, i>>}
  /\ by' = [by EXCEPT ![i] = mine[w][i]]
  /\ UNCHANGED <<state, number, count, result, mine, crashed, hands, finishes>>

(* queue.update, content.set_done, set_failed and link_duplicate *)
End(w, i, r) ==
  /\ Holds(w, i) /\ (Open(i) \/ (~Once /\ result[i] = r))
  /\ state' = [state EXCEPT ![i] = After(r)]
  /\ result' = [result EXCEPT ![i] = r]
  /\ live' = live \ {<<w, i>>}
  /\ by' = [by EXCEPT ![i] = mine[w][i]]
  /\ finishes' = [finishes EXCEPT ![i] = @ + 1]
  /\ UNCHANGED <<number, count, ended, writes, mine, crashed, hands>>

Again(w, i, r) == Holds(w, i) /\ result[i] = r /\ UNCHANGED vars

Refused(w, i, r) == ~(Holds(w, i) /\ (Open(i) \/ result[i] = r)) /\ UNCHANGED vars

(* An item that nobody holds is set by hand, or gets new segments. *)
ByHand(i, to) ==
  /\ hands < Hands /\ to \in {"waiting", "skipped"}
  /\ state[i] # "working" \/ ended[i]
  /\ state' = [state EXCEPT ![i] = to]
  /\ count' = [count EXCEPT ![i] = IF to = "waiting" THEN 0 ELSE @]
  /\ result' = [result EXCEPT ![i] = IF state[i] = "working" THEN "by hand" ELSE @]
  /\ hands' = hands + 1
  /\ UNCHANGED <<number, ended, writes, mine, crashed, live, by, finishes>>

(* Time goes on. *)
Expire(i) ==
  /\ Ends /\ state[i] = "working" /\ ~ended[i]
  /\ ended' = [ended EXCEPT ![i] = TRUE]
  /\ live' = Others(i)
  /\ UNCHANGED <<state, number, count, result, writes, mine, crashed, hands, by, finishes>>

Due(i) ==
  /\ state[i] = "later"
  /\ state' = [state EXCEPT ![i] = "waiting"]
  /\ UNCHANGED <<number, count, result, ended, writes, mine, crashed, hands, live, by, finishes>>

Crash(w) ==
  /\ w \notin crashed
  /\ crashed' = crashed \cup {w}
  /\ mine' = [mine EXCEPT ![w] = [i \in Items |-> 0]]
  /\ live' = {p \in live : p[1] # w}
  /\ UNCHANGED <<state, number, count, result, ended, writes, hands, by, finishes>>

Ask(i) == (\E w \in Workers : HandOut(w, i)) \/ GiveUp(i)

Next ==
  \/ \E w \in Workers, i \in Items : HandOut(w, i)
  \/ \E i \in Items : GiveUp(i)
  \/ \E i \in Items : Held(i)
  \/ \E w \in Workers, i \in Items : Renew(w, i)
  \/ \E w \in Workers, i \in Items, r \in Results : End(w, i, r)
  \/ \E w \in Workers, i \in Items, r \in Results : Again(w, i, r)
  \/ \E w \in Workers, i \in Items, r \in Results : Refused(w, i, r)
  \/ \E i \in Items, to \in {"waiting", "skipped"} : ByHand(i, to)
  \/ \E i \in Items : Expire(i)
  \/ \E i \in Items : Due(i)
  \/ \E w \in Workers : Crash(w)

(* Workers go on asking, and time goes on. Nobody has to finish anything. *)
Spec ==
  /\ Init /\ [][Next]_vars
  /\ \A i \in Items : WF_vars(Ask(i)) /\ WF_vars(Expire(i)) /\ WF_vars(Due(i))
=============================================================================
