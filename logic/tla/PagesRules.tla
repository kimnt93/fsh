----------------------------- MODULE PagesRules -----------------------------
(* What the pages on sites promise: issue 12, rule SIT-R4. Statements only. *)
EXTENDS Pages

(* SIT-R4: one page for each site, and it belongs to one run. *)
SIT_R4_ONE == \A p, q \in live : p[2] = q[2] => p[1] = q[1]

(* SIT-R4: never more than three pages (small.cfg: one). *)
SIT_R4_THREE == Cardinality({p[2] : p \in live}) <= Most

(* SIT-R4, the allowed case: the page of a killed run is free again. *)
SIT_R4_FREE == \A r \in Runs, s \in Sites : (r \in dead /\ <<r, s>> \in live) ~> (<<r, s>> \notin live)
=============================================================================
