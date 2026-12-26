import Limits.Rule
import Support.Model
/-! What the support of a card promises: CNF-R1 to CNF-R3 of the plan. Statements only. -/
namespace Support

/-- A day, `n` people, the quotes of a card and of the cards that contradict it, and one more quote of the card. -/
structure Case where
  n : Nat
  day : Nat
  own : List Said
  others : List (List Said)
  more : Said

def Case.quotes (c : Case) : List Said := all c.own c.others
def Case.F (c : Case) : Nat := total c.n (pro c.day c.quotes)
def Case.A (c : Case) : Nat := total c.n (con c.day c.quotes)

/-- CNF-R1: the value is the largest whole number that is not above 100 × (10 + F) / (20 + F + A), and it lies between 0 and 100. -/
def CNF_R1 : Rule Case where
  applies c := c.own ≠ []
  holds c := ∃ v, value c.n c.day c.own c.others = some v ∧ v ≤ 100 ∧
    v * (20 + c.F + c.A) ≤ 100 * (10 + c.F) ∧ 100 * (10 + c.F) < (v + 1) * (20 + c.F + c.A)

/-- CNF-R2: one more quote for the card never lowers the value of that day, one more quote against it never raises it, whoever says it and whenever. -/
def CNF_R2 : Rule Case where
  applies c := c.own ≠ []
  holds c := ∃ v w, value c.n c.day c.own c.others = some v ∧ value c.n c.day (c.more :: c.own) c.others = some w ∧
    if c.more.against then w ≤ v else v ≤ w

/-- CNF-R3: whoever has said something counts on the side of their newest statement `t`, with the weight of one statement, and on the other side not at all. -/
def CNF_R3 : Rule (Case × Nat × Said) where
  applies x := x.2.2 ∈ x.1.quotes ∧ x.2.2.person = x.2.1 ∧ ∀ q ∈ x.1.quotes, q.person = x.2.1 → q = x.2.2 ∨ q.before x.2.2
  holds x := if x.2.2.against
    then pro x.1.day x.1.quotes x.2.1 = 0 ∧ ∃ q ∈ x.1.quotes, q.of x.2.1 true ∧ con x.1.day x.1.quotes x.2.1 = q.weight x.1.day
    else con x.1.day x.1.quotes x.2.1 = 0 ∧ ∃ q ∈ x.1.quotes, q.of x.2.1 false ∧ pro x.1.day x.1.quotes x.2.1 = q.weight x.1.day

end Support
