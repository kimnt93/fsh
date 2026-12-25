---------------------------- MODULE ProfileRun ----------------------------
(* Is a recorded run of the real commands a behaviour of the model? Every    *)
(* line of the file named by RUN must be one action with the recorded        *)
(* values. The gate reads the two messages of Judge: keep their words.       *)
EXTENDS ProfileRules, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name

Logged ==
  \/ Is("lock") /\ E.ok /\ TakeLock(E.by)
  \/ Is("lock") /\ ~E.ok /\ NoLock(E.by)
  \/ Is("look") /\ E.found = Found /\ LookAround(E.by)
  \/ Is("unlock") /\ Unlock(E.by)
  \/ Is("fork") /\ Fork(E.by)
  \/ Is("exec") /\ Exec(E.by)
  \/ Is("closed") /\ Closed(E.by)
  \/ Is("driver") /\ Driver(E.by)
  \/ Is("ask") /\ Ask(E.by)
  \/ Is("spawn") /\ Spawn(E.by)
  \/ Is("shut") /\ Shut(E.by)
  \/ Is("stop") /\ Stop(E.by)
  \/ Is("kill") /\ Kill(E.by)
  \/ Is("driver_gone") /\ DriverGone(E.by)

RunSpec == Init /\ line = 1 /\ [][Logged /\ line' = line + 1]_<<vars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
