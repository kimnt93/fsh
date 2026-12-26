import Limits.Rule
import Merge.Model
/-! What a merge of two people and its undo promise: MRG-R2 and MRG-R4 of the plan. Statements only. -/
namespace Merge

/-- Anything happens; `a` is merged into `b`; then rows come and more people are merged, these two among them. -/
structure Story where
  before : List Call
  a : Nat
  b : Nat
  later : List Call

/-- A new row, or another merge. -/
def Call.comes : Call → Prop
  | .add _ => True
  | .merge _ _ => True
  | _ => False

def Story.then_ (h : Story) : State := play start h.before
def Story.last (h : Story) : State := play h.then_ (.merge h.a h.b :: h.later)
def Story.undone (h : Story) : State := step h.last (.undo h.then_.next)

def State.owner (s : State) (i : Nat) : Option Nat := s.rows[i]?.map Row.owner

/-- MRG-R2: the undo gives `a` the rows that were `a`'s before the merge, wherever they went since, and leaves every other row with whom it is. -/
def MRG_R2 : Rule Story where
  applies h := h.a ≠ h.b ∧ h.then_.into h.a = none ∧ h.then_.into h.b = none ∧ ∀ c ∈ h.later, c.comes
  holds h := h.undone.into h.a = none ∧ ∀ i : Nat,
    (h.then_.owner i = some h.a → h.undone.owner i = some h.a) ∧ (h.then_.owner i ≠ some h.a → h.undone.owner i = h.last.owner i)

/-- MRG-R4: after any history each person leads to one who is not merged. In a circle nobody ever gets there. -/
def MRG_R4 : Rule (List Call) where
  applies _ := True
  holds calls := ∀ p : Nat, ∃ n : Nat, (play start calls).into (lead (play start calls).into n p) = none

end Merge
