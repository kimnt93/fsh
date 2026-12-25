------------------------------ MODULE PagesRun ------------------------------
(* Is a recorded run of the real take_step, close_page and stop a behaviour  *)
(* of the model? Every line of the file named by RUN must be one action with *)
(* the recorded values. The gate reads the two messages of Judge.            *)
EXTENDS PagesRules, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name

Logged ==
  \/ Is("step") /\ E.ok /\ Step(E.run, E.site)
  \/ Is("step") /\ ~E.ok /\ Refused(E.run, E.site)
  \/ Is("close") /\ E.ok /\ Close(E.run, E.site)
  \/ Is("close") /\ ~E.ok /\ CloseNot(E.run, E.site)
  \/ Is("expire") /\ Expire(E.site)
  \/ Is("stop") /\ Stop(E.site)
  \/ Is("resume") /\ Resume(E.site)
  \/ Is("kill") /\ Kill(E.run)

RunSpec == Init /\ line = 1 /\ [][Logged /\ line' = line + 1]_<<vars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
