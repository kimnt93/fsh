------------------------------- MODULE Pages -------------------------------
(* The model of fsh/core/sites.py: runs of the agent want pages on sites. One *)
(* action is one transaction of take_step, close_page or stop. The file holds *)
(* a row per site; `live` is what is really so: which run took a step there   *)
(* less than ten minutes ago and has not given the page back.                 *)
(* That fsh never thinks a page older than it is, whatever the clock does, is *)
(* Limits.Fair.age in logic/lean.                                             *)
EXTENDS Naturals, FiniteSets

CONSTANTS
  Runs, Sites,
  Most,         \* sites.py:PAGES
  Own           \* the protection: a page belongs to the run that opened it. TRUE is the code

VARIABLES
  row,          \* site -> the run in the table `page`, 0: no row
  fresh,        \* the sites whose row is younger than ten minutes
  live,         \* <<run, site>>: the run has the page
  stopped,      \* the sites that are stopped
  dead          \* the runs that were killed; nothing is written down about it

vars == <<row, fresh, live, stopped, dead>>
Others(r, s) == s \in fresh /\ row[s] # r
Full(s) == s \notin fresh /\ Cardinality(fresh) >= Most
Allowed(r, s) == s \notin stopped /\ (~Own \/ ~Others(r, s)) /\ ~Full(s)
Without(s) == {p \in live : p[2] # s}

Init ==
  /\ row = [s \in Sites |-> 0]
  /\ fresh = {} /\ live = {} /\ stopped = {} /\ dead = {}

(* sites.py:take_step *)
Step(r, s) ==
  /\ r \notin dead /\ Allowed(r, s)
  /\ row' = [row EXCEPT ![s] = r]
  /\ fresh' = fresh \cup {s}
  /\ live' = live \cup {<<r, s>>}
  /\ UNCHANGED <<stopped, dead>>

Refused(r, s) == r \notin dead /\ ~Allowed(r, s) /\ UNCHANGED vars

(* sites.py:close_page; a run whose page another one has by now changes nothing *)
Close(r, s) ==
  /\ r \notin dead /\ row[s] = r
  /\ row' = [row EXCEPT ![s] = 0]
  /\ fresh' = fresh \ {s}
  /\ live' = live \ {<<r, s>>}
  /\ UNCHANGED <<stopped, dead>>

CloseNot(r, s) == r \notin dead /\ row[s] # r /\ UNCHANGED vars

(* Ten minutes without a step on the site. *)
Expire(s) ==
  /\ s \in fresh
  /\ fresh' = fresh \ {s}
  /\ live' = Without(s)
  /\ UNCHANGED <<row, stopped, dead>>

(* sites.py:stop and resume *)
Stop(s) ==
  /\ stopped' = stopped \cup {s}
  /\ row' = [row EXCEPT ![s] = 0]
  /\ fresh' = fresh \ {s}
  /\ live' = Without(s)
  /\ UNCHANGED dead

Resume(s) == s \in stopped /\ stopped' = stopped \ {s} /\ UNCHANGED <<row, fresh, live, dead>>

Kill(r) == r \notin dead /\ dead' = dead \cup {r} /\ UNCHANGED <<row, fresh, live, stopped>>

Next ==
  \/ \E r \in Runs, s \in Sites : Step(r, s)
  \/ \E r \in Runs, s \in Sites : Refused(r, s)
  \/ \E r \in Runs, s \in Sites : Close(r, s)
  \/ \E r \in Runs, s \in Sites : CloseNot(r, s)
  \/ \E s \in Sites : Expire(s)
  \/ \E s \in Sites : Stop(s)
  \/ \E s \in Sites : Resume(s)
  \/ \E r \in Runs : Kill(r)

(* Only time is sure to go on. *)
Spec == Init /\ [][Next]_vars /\ \A s \in Sites : WF_vars(Expire(s))
=============================================================================
