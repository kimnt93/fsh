/-! The shape of a rule. Copy this file as it is: the gate reads the two fields by name. -/

/-- For every input the rule `applies` to, it `holds`. The gate wants two theorems per rule: that it holds for every
input it applies to (or that it does not), and that some input exists that it applies to. -/
structure Rule (Input : Type) where
  applies : Input → Prop
  holds : Input → Prop

/-- What `theorem` proves. -/
def Rule.Always {Input : Type} (r : Rule Input) : Prop := ∀ x, r.applies x → r.holds x

/-- What `reached` proves: without it, a rule about nothing would pass. -/
def Rule.Reached {Input : Type} (r : Rule Input) : Prop := ∃ x, r.applies x
