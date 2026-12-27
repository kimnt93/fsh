---------------------------- MODULE FolderRules ----------------------------
(* What the folder of a site promises: rule SES-R3 of the plan. Statements only. *)
EXTENDS Folder

(* SES-R3: one process at a time has the folder of a site: an import or a session. *)
SES_R3 == \A p, q \in Who : p \in fox /\ q \in fox => p = q

(* Whatever is cut off, a whole login is there, and no session starts without it. *)
SES_R3_WHOLE == (path \/ old) /\ \A s \in Sessions : driver[s] = "asked" => path

(* SES-R3, the allowed case: when the session has ended, the folder is free again. *)
SES_R3_FREE == (fox # {}) ~> (holds = {} /\ fox = {})
=============================================================================
