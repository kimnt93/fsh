/-! `fsh/core/support.py`: how well a claim is supported on one day. People, quotes and days are numbers; only quotes that are live on that day come in. -/
namespace Support

inductive Level where | anecdotal | claimed | backtested | audited
inductive Kind where | definition | mechanism | metric | rule | setup | practice | observation

def Level.weight : Level → Nat
  | .anecdotal => 5
  | .claimed => 10
  | .backtested => 20
  | .audited => 30

/-- Percent of the weight, by the days since it was said. -/
def Kind.share (days : Nat) : Kind → Nat
  | .definition | .mechanism | .metric => 100
  | .rule | .setup | .practice => if days ≤ 1095 then 100 else 50
  | .observation => if days ≤ 90 then 100 else if days ≤ 365 then 50 else 20

structure Said where
  quote : Nat
  said : Nat              -- the day
  person : Nat            -- 0: all of whom it is not settled who they are
  against : Bool
  level : Level
  kind : Kind

def Said.weight (day : Nat) (q : Said) : Nat := q.level.weight * q.kind.share (day - q.said) / 100

/-- Said earlier; on one day: stored earlier. -/
def Said.before (q r : Said) : Prop := q.said < r.said ∨ (q.said = r.said ∧ q.quote < r.quote)
instance (q r : Said) : Decidable (q.before r) := by unfold Said.before; infer_instance

def Said.of (p : Nat) (against : Bool) (q : Said) : Bool := q.person == p && q.against == against

/-- The strongest statement of `p` on one side. -/
def strongest (day p : Nat) (against : Bool) (qs : List Said) : Nat :=
  qs.foldr (fun q m => if q.of p against then max (q.weight day) m else m) 0

/-- `p` stands for the claim: something `p` said for it is newer than all that `p` said against it. -/
def stands (p : Nat) (qs : List Said) : Bool :=
  qs.any fun q => q.of p false && qs.all fun r => !r.of p true || decide (r.before q)

def pro (day : Nat) (qs : List Said) (p : Nat) : Nat := if stands p qs then strongest day p false qs else 0
def con (day : Nat) (qs : List Said) (p : Nat) : Nat := if stands p qs then 0 else strongest day p true qs

/-- Over the people `0 … n - 1`. -/
def total (n : Nat) (f : Nat → Nat) : Nat := (List.range n).foldr (fun p sum => f p + sum) 0

def formula (pro con : Nat) : Nat := 100 * (10 + pro) / (20 + pro + con)

/-- What the people say who support another card: against this one. -/
def turned (qs : List Said) : List Said :=
  (qs.filter fun q => !q.against && stands q.person qs).map fun q => { q with against := true }

/-- The quotes of the card, and those of each card that contradicts it openly. -/
def all (own : List Said) (others : List (List Said)) : List Said := own ++ others.flatMap turned

def value (n day : Nat) (own : List Said) (others : List (List Said)) : Option Nat :=
  if own.isEmpty then none else some (formula (total n (pro day (all own others))) (total n (con day (all own others))))

end Support
