------------------------------ MODULE Profile ------------------------------
(* The model of fsh/browser/chrome.py and window.py: commands of the agent   *)
(* and of the user want one browser profile. One action is one call to the   *)
(* outside, so a command can be killed between any two of them. Chrome goes  *)
(* on without the command that started it.                                   *)
EXTENDS Naturals

CONSTANTS
  Agents, People,
  MaxKill,      \* how often a command may be killed
  (* The protections. TRUE is the code; the gate switches one off to see that the rule needs it. *)
  Lock,         \* Profile.lock: one command at a time looks and starts
  Look,         \* take, give_back: a Chrome or driver that still runs is found in the list of processes
  Keep          \* window._open: the new process inherits the lock before it is Chrome

VARIABLES
  at,           \* command -> what it did last
  fsh,          \* the commands that hold the lock
  kept,         \* the people whose window holds the lock
  child,        \* the people whose window is a new process, but not Chrome yet
  driver,       \* agent -> none, idle, asked (to start Chrome), busy
  chrome,       \* whose Chrome has the profile
  kills

vars == <<at, fsh, kept, child, driver, chrome, kills>>
Who == Agents \cup People
Free == ~Lock \/ (fsh = {} /\ kept = {})
Found == Look /\ (chrome # {} \/ \E a \in Agents : driver[a] # "none")

Init ==
  /\ at = [p \in Who |-> "idle"]
  /\ fsh = {} /\ kept = {} /\ child = {} /\ chrome = {}
  /\ driver = [a \in Agents |-> "none"]
  /\ kills = 0

Goes(p, next) == at' = [at EXCEPT ![p] = next]

(* chrome.py:Profile.lock *)
TakeLock(p) ==
  /\ at[p] = "idle" /\ Free
  /\ fsh' = fsh \cup {p}
  /\ Goes(p, "locked")
  /\ UNCHANGED <<kept, child, driver, chrome, kills>>

NoLock(p) == at[p] = "idle" /\ ~Free /\ Goes(p, "without") /\ UNCHANGED <<fsh, kept, child, driver, chrome, kills>>

(* chrome.py:take and give_back, window.py:_until_closed: the call of Profile.browsers *)
LookAround(p) ==
  /\ \/ at[p] = "locked" /\ Goes(p, IF Found THEN "refused" ELSE "clear")
     \/ at[p] = "without" /\ Goes(p, "idle")
     \/ at[p] = "ending" /\ Goes(p, IF Found THEN "ending" ELSE "done")
     \/ at[p] = "watching" /\ p \notin child /\ p \notin chrome /\ Goes(p, IF Found THEN "watching" ELSE "done")
  /\ UNCHANGED <<fsh, kept, child, driver, chrome, kills>>

(* chrome.py:Profile.unlock *)
Unlock(p) ==
  /\ at[p] \in {"refused", "done"}
  /\ fsh' = fsh \ {p}
  /\ Goes(p, "idle")
  /\ UNCHANGED <<kept, child, driver, chrome, kills>>

(* window.py:_open; the system makes the process first, then it becomes Chrome *)
Fork(u) ==
  /\ at[u] = "clear"
  /\ child' = child \cup {u}
  /\ kept' = IF Keep THEN kept \cup {u} ELSE kept
  /\ Goes(u, "watching")
  /\ UNCHANGED <<fsh, driver, chrome, kills>>

Exec(u) ==
  /\ u \in child
  /\ child' = child \ {u}
  /\ chrome' = chrome \cup {u}
  /\ UNCHANGED <<at, fsh, kept, driver, kills>>

(* The user closes the window. *)
Closed(u) ==
  /\ u \in chrome
  /\ chrome' = chrome \ {u}
  /\ kept' = kept \ {u}
  /\ UNCHANGED <<at, fsh, child, driver, kills>>

(* chrome.py:_driver *)
Driver(a) ==
  /\ at[a] = "clear"
  /\ driver' = [driver EXCEPT ![a] = "idle"]
  /\ Goes(a, "driven")
  /\ UNCHANGED <<fsh, kept, child, chrome, kills>>

(* chrome.py:_launch asks the driver; the driver starts Chrome, also when the command is gone by then *)
Ask(a) ==
  /\ at[a] = "driven"
  /\ driver' = [driver EXCEPT ![a] = "asked"]
  /\ Goes(a, "asking")
  /\ UNCHANGED <<fsh, kept, child, chrome, kills>>

Spawn(a) ==
  /\ driver[a] = "asked"
  /\ driver' = [driver EXCEPT ![a] = "busy"]
  /\ chrome' = chrome \cup {a}
  /\ UNCHANGED <<at, fsh, kept, child, kills>>

(* chrome.py:start, the close of its answer *)
Shut(a) ==
  /\ at[a] = "asking" /\ driver[a] = "busy"
  /\ chrome' = chrome \ {a}
  /\ Goes(a, "shut")
  /\ UNCHANGED <<fsh, kept, child, driver, kills>>

Stop(a) ==
  /\ at[a] = "shut"
  /\ driver' = [driver EXCEPT ![a] = "none"]
  /\ Goes(a, "ending")
  /\ UNCHANGED <<fsh, kept, child, chrome, kills>>

(* The command is killed: the system closes its lock, and nothing else happens. *)
Kill(p) ==
  /\ at[p] # "idle" /\ kills < MaxKill
  /\ kills' = kills + 1
  /\ fsh' = fsh \ {p}
  /\ Goes(p, "idle")
  /\ UNCHANGED <<kept, child, driver, chrome>>

(* A driver whose command is gone notices it, and takes its Chrome along. *)
Alone(a) == driver[a] # "none" /\ at[a] \notin {"driven", "asking", "shut"}
DriverGone(a) ==
  /\ Alone(a) /\ driver[a] # "asked"
  /\ driver' = [driver EXCEPT ![a] = "none"]
  /\ chrome' = chrome \ {a}
  /\ UNCHANGED <<at, fsh, kept, child, kills>>

Next ==
  \/ \E p \in Who : TakeLock(p)
  \/ \E p \in Who : NoLock(p)
  \/ \E p \in Who : LookAround(p)
  \/ \E p \in Who : Unlock(p)
  \/ \E u \in People : Fork(u)
  \/ \E u \in People : Exec(u)
  \/ \E u \in People : Closed(u)
  \/ \E a \in Agents : Driver(a)
  \/ \E a \in Agents : Ask(a)
  \/ \E a \in Agents : Spawn(a)
  \/ \E a \in Agents : Shut(a)
  \/ \E a \in Agents : Stop(a)
  \/ \E p \in Who : Kill(p)
  \/ \E a \in Agents : DriverGone(a)

(* What must happen sooner or later: the user closes the window, the agent is done; nobody has to be killed or to begin. *)
Fair ==
  /\ \A p \in Who : WF_vars(LookAround(p)) /\ WF_vars(Unlock(p))
  /\ \A u \in People : WF_vars(Fork(u)) /\ WF_vars(Exec(u)) /\ WF_vars(Closed(u))
  /\ \A a \in Agents : WF_vars(Driver(a)) /\ WF_vars(Ask(a)) /\ WF_vars(Spawn(a)) /\ WF_vars(Shut(a)) /\ WF_vars(Stop(a)) /\ WF_vars(DriverGone(a))

Spec == Init /\ [][Next]_vars /\ Fair
=============================================================================
