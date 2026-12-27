------------------------------ MODULE Folder ------------------------------
(* The model of fsh/browser/firefox.py (held, take, Folder, start) and of     *)
(* fsh/commands/site.py (_bring): sessions and imports want the folder of one *)
(* site. One action is one call to the outside, so a command can be killed    *)
(* between any two of them. Firefox and its driver go on for a while without  *)
(* the command that started them.                                             *)
EXTENDS Naturals

CONSTANTS
  Sessions, Imports,
  MaxKill,      \* how often a command may be killed
  (* The protections. TRUE is the code; the gate switches one off to see that the rule needs it. *)
  Lock,         \* Folder.lock: one command at a time
  Look,         \* Folder.left: a Firefox or driver that still runs is found in the list of processes
  Tidy          \* Folder.tidy: a login that a cut-off import has put aside comes back

VARIABLES
  at,           \* command -> what it did last
  holds,        \* the commands that hold the lock
  driver,       \* command -> none, idle, asked (to start Firefox), busy
  fox,          \* whose Firefox runs
  path, new, old,  \* is a login in the folder, in the one of an import beside it, in the one that was put aside?
  kills

vars == <<at, holds, driver, fox, path, new, old, kills>>
disk == <<path, new, old>>
Who == Sessions \cup Imports
Free == ~Lock \/ holds = {}
Found == Look /\ (fox # {} \/ \E p \in Who : driver[p] # "none")

Init ==
  /\ at = [p \in Who |-> "idle"]
  /\ holds = {} /\ fox = {}
  /\ driver = [p \in Who |-> "none"]
  /\ path = TRUE /\ new = FALSE /\ old = FALSE  \* there is a login, which nothing may lose
  /\ kills = 0

Goes(p, next) == at' = [at EXCEPT ![p] = next]

(* Folder.lock *)
TakeLock(p) ==
  /\ at[p] = "idle" /\ Free
  /\ holds' = holds \cup {p}
  /\ Goes(p, "locked")
  /\ UNCHANGED <<driver, fox, disk, kills>>

NoLock(p) == at[p] = "idle" /\ ~Free /\ UNCHANGED vars

(* take: the call of Folder.left *)
LookAround(p) ==
  /\ at[p] \in {"locked", "found"}
  /\ Goes(p, IF Found THEN "found" ELSE "tidy")
  /\ UNCHANGED <<holds, driver, fox, disk, kills>>

(* Folder.end: in take, after some looks; in held, at the end *)
End(p) ==
  /\ \/ at[p] = "found" /\ Goes(p, "locked")
     \/ at[p] \in {"stopped", "swapped"} /\ Goes(p, "tidy at the end")
  /\ fox' = {}
  /\ driver' = [q \in Who |-> "none"]
  /\ UNCHANGED <<holds, disk, kills>>

(* Folder.tidy *)
PutBack(p) ==
  /\ Tidy /\ at[p] \in {"tidy", "tidy at the end"} /\ old /\ ~path
  /\ path' = TRUE /\ old' = FALSE
  /\ UNCHANGED <<at, holds, driver, fox, new, kills>>

DropOld(p) ==
  /\ \/ at[p] \in {"tidy", "tidy at the end"} /\ old /\ path /\ UNCHANGED at
     \/ at[p] = "into" /\ Goes(p, "swapped")
  /\ old' = FALSE
  /\ UNCHANGED <<holds, driver, fox, path, new, kills>>

DropNew(p) ==
  /\ \/ at[p] = "tidy" /\ Goes(p, "clear")
     \/ at[p] = "tidy at the end" /\ Goes(p, "done")
  /\ ~old \/ ~Tidy
  /\ new' = FALSE
  /\ UNCHANGED <<holds, driver, fox, path, old, kills>>

(* firefox.py:start; an import opens the folder beside the real one *)
Driver(p) ==
  /\ at[p] = "clear"
  /\ driver' = [driver EXCEPT ![p] = "idle"]
  /\ new' = IF p \in Imports THEN TRUE ELSE new
  /\ Goes(p, "driven")
  /\ UNCHANGED <<holds, fox, path, old, kills>>

Ask(p) ==
  /\ at[p] = "driven"
  /\ driver' = [driver EXCEPT ![p] = "asked"]
  /\ Goes(p, "asking")
  /\ UNCHANGED <<holds, fox, disk, kills>>

(* The driver starts Firefox, also when the command is gone by then. *)
Spawn(p) ==
  /\ driver[p] = "asked"
  /\ driver' = [driver EXCEPT ![p] = "busy"]
  /\ fox' = fox \cup {p}
  /\ UNCHANGED <<at, holds, disk, kills>>

(* Browser.close *)
Shut(p) ==
  /\ at[p] = "asking" /\ driver[p] = "busy"
  /\ fox' = fox \ {p}
  /\ Goes(p, "shut")
  /\ UNCHANGED <<holds, driver, disk, kills>>

Stop(p) ==
  /\ at[p] = "shut"
  /\ driver' = [driver EXCEPT ![p] = "none"]
  /\ Goes(p, "stopped")
  /\ UNCHANGED <<holds, fox, disk, kills>>

(* Folder.swap, only when the site has accepted the new login; else End follows at once *)
Aside(p) ==
  /\ p \in Imports /\ at[p] = "stopped" /\ path
  /\ path' = FALSE /\ old' = TRUE
  /\ Goes(p, "aside")
  /\ UNCHANGED <<holds, driver, fox, new, kills>>

Into(p) ==
  /\ at[p] = "aside" /\ new
  /\ path' = TRUE /\ new' = FALSE
  /\ Goes(p, "into")
  /\ UNCHANGED <<holds, driver, fox, old, kills>>

(* Folder.unlock *)
Unlock(p) ==
  /\ at[p] = "done"
  /\ holds' = holds \ {p}
  /\ Goes(p, "idle")
  /\ UNCHANGED <<driver, fox, disk, kills>>

(* The command is killed: the system closes its lock, and nothing else happens. *)
Kill(p) ==
  /\ at[p] # "idle" /\ kills < MaxKill
  /\ kills' = kills + 1
  /\ holds' = holds \ {p}
  /\ Goes(p, "idle")
  /\ UNCHANGED <<driver, fox, disk>>

(* A driver whose command is gone notices it, and takes its Firefox along. *)
Alone(p) == driver[p] # "none" /\ at[p] \notin {"driven", "asking", "shut"}
DriverGone(p) ==
  /\ Alone(p) /\ driver[p] # "asked"
  /\ driver' = [driver EXCEPT ![p] = "none"]
  /\ fox' = fox \ {p}
  /\ UNCHANGED <<at, holds, disk, kills>>

Next ==
  \E p \in Who :
    \/ TakeLock(p) \/ NoLock(p) \/ LookAround(p) \/ End(p) \/ PutBack(p) \/ DropOld(p) \/ DropNew(p)
    \/ Driver(p) \/ Ask(p) \/ Spawn(p) \/ Shut(p) \/ Stop(p) \/ Aside(p) \/ Into(p) \/ Unlock(p)
    \/ Kill(p) \/ DriverGone(p)

(* What must happen sooner or later: every command goes on until it is done; nobody has to be killed or to begin. *)
Fair ==
  \A p \in Who :
    /\ WF_vars(LookAround(p) /\ at'[p] # at[p]) /\ WF_vars(End(p)) /\ WF_vars(PutBack(p)) /\ WF_vars(DropOld(p)) /\ WF_vars(DropNew(p))
    /\ WF_vars(Driver(p)) /\ WF_vars(Ask(p)) /\ WF_vars(Spawn(p)) /\ WF_vars(Shut(p)) /\ WF_vars(Stop(p))
    /\ WF_vars(Into(p)) /\ WF_vars(Unlock(p)) /\ WF_vars(DriverGone(p))

Spec == Init /\ [][Next]_vars /\ Fair
=============================================================================
