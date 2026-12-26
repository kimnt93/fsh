/-! `fsh/core/person_merge.py`: people as numbers, and the rows that belong to them. A row keeps the merges it went with, the newest first. -/
namespace Merge

/-- One merge that has moved a row. -/
structure Went where
  id : Nat
  src : Nat
  dst : Nat

structure Row where
  owner : Nat
  way : List Went

structure Made where
  id : Nat
  src : Nat
  live : Bool

structure State where
  into : Nat → Option Nat -- `persons.merged_into`
  rows : List Row
  made : List Made        -- newest first
  next : Nat              -- the number of the next merge

inductive Call where
  | add (p : Nat)         -- a new row for this person
  | merge (a b : Nat)
  | undo (k : Nat)
  | give (i p : Nat)      -- somebody decides that row `i` is this person's

def start : State := ⟨fun _ => none, [], [], 1⟩

/-- `persons.resolve_id`: follow `merged_into`, at most `n` times. -/
def lead (into : Nat → Option Nat) : Nat → Nat → Nat
  | 0, p => p
  | n + 1, p => match into p with
    | none => p
    | some q => lead into n q

/-- `_on_the_way`: from the newest merge backwards each one must have brought the row to where it was next. Answers whom it goes back to. -/
def home (k : Nat) : Nat → List Went → Option (Nat × List Went)
  | _, [] => none
  | owner, w :: rest => if w.dst = owner then (if w.id = k then some (w.src, rest) else home k w.src rest) else none

def Row.back (k : Nat) (r : Row) : Row := match home k r.owner r.way with
  | some (p, rest) => ⟨p, rest⟩
  | none => ⟨r.owner, r.way.filter (fun w => w.id != k)⟩

def Row.go (id a b : Nat) (r : Row) : Row := if r.owner = a then ⟨b, ⟨id, a, b⟩ :: r.way⟩ else r

def set (f : Nat → Option Nat) (p : Nat) (v : Option Nat) : Nat → Option Nat := fun x => if x = p then v else f x

def step (s : State) : Call → State
  | .add p => { s with rows := s.rows ++ [⟨lead s.into s.next p, []⟩] }
  | .merge a b =>
    if a = b ∨ s.into a ≠ none ∨ s.into b ≠ none then s
    else ⟨set s.into a (some b), s.rows.map (Row.go s.next a b), ⟨s.next, a, true⟩ :: s.made, s.next + 1⟩
  | .undo k => match s.made.find? (fun m => m.id == k) with
    | some m => if m.live then
        ⟨set s.into m.src none, s.rows.map (Row.back k), s.made.map (fun x => if x.id = k then { x with live := false } else x), s.next⟩
      else s
    | none => s
  | .give i p => { s with rows := s.rows.modify i (fun r => { r with owner := lead s.into s.next p }) }

def play (s : State) (calls : List Call) : State := calls.foldl step s

end Merge
