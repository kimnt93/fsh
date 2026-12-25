--------------------------- MODULE ProfileRules ---------------------------
(* What the browser profile promises: plan v2, rule SES-R3. Statements only. *)
EXTENDS Profile

(* SES-R3: agent and user never have the profile at the same time. *)
SES_R3 == ~ \E a \in Agents, u \in People : a \in chrome /\ u \in chrome

(* SES-R3, the allowed case: after the window is closed the profile is free again. *)
SES_R3_FREE == (chrome # {}) ~> (fsh = {} /\ kept = {} /\ child = {} /\ chrome = {})
=============================================================================
