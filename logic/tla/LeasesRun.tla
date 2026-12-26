------------------------------ MODULE LeasesRun ------------------------------
(* Is a recorded run of the real queue, or of the real contents, a behaviour *)
(* of the model? Every line of the file named by RUN must be one action with *)
(* the recorded values. The gate reads the two messages of Judge.            *)
EXTENDS LeasesRules, Sequences, TLC, TLCExt, Json, IOUtils

Run == ndJsonDeserialize(IOEnv.RUN)
VARIABLE line
E == Run[line]
Is(name) == line <= Len(Run) /\ E.event = name

Logged ==
  \/ Is("hand out") /\ HandOut(E.worker, E.item) /\ E.lease = number[E.item] + 1
  \/ Is("held") /\ Held(E.item)
  \/ Is("give up") /\ GiveUp(E.item)
  \/ Is("renew") /\ Renew(E.worker, E.item)
  \/ Is("end") /\ End(E.worker, E.item, E.as)
  \/ Is("again") /\ Again(E.worker, E.item, E.as)
  \/ Is("refused") /\ Refused(E.worker, E.item, E.as)
  \/ Is("by hand") /\ ByHand(E.item, E.to)
  \/ Is("expire") /\ Expire(E.item)
  \/ Is("due") /\ Due(E.item)
  \/ Is("crash") /\ Crash(E.worker)

RunSpec == Init /\ line = 1 /\ [][Logged /\ line' = line + 1]_<<vars, line>>

Judge ==
  LET taken == TLCGet("stats").diameter - 1 IN
  IF taken = Len(Run) THEN PrintT("RUN ACCEPTED, events " \o ToString(taken))
  ELSE PrintT("RUN REFUSED at event " \o ToString(taken + 1) \o ": " \o ToString(Run[taken + 1]))
=============================================================================
