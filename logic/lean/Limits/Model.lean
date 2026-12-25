/-! The model of the limits, line by line as in `fsh/core/budgets.py`, `fsh/core/sources.py` and `fsh/core/sites.py`, for one source and one
site. Times are whole milliseconds. -/
namespace Limits

def GAP : Int := 5000
def HOUR : Int := 3600000
def DAY : Int := 86400000

/-- `budgets.py:Taken`. `low` is its `at`. `real` is what a watch showed that nobody can set: the code has no such field, and no line of the
model reads it. The rules are about it. -/
structure Taken where
  said : Int
  low : Int
  real : Int

/-- `budgets.py:Taken.seen` -/
def Taken.seen (now : Int) (t : Taken) : Taken := { t with low := min t.low now }

/-- `budgets.py:Taken.age` -/
def Taken.age (now : Int) (t : Taken) : Int := if t.said ≤ now then now - t.said else now - min t.low now

/-- `budgets.py:wait_for` -/
def waitFor (ages : List Int) (window : Int) (limit : Nat) : Int :=
  match ((ages.filter (· < window)).mergeSort)[limit - 1]? with
  | some a => window - a
  | none => 0

/-- The rows of one source in `request` and `day`: a day stands here once for each request that is counted under it. -/
structure Counts where
  taken : List Taken
  days : List Int

/-- Do these belong to a later day of the clock, and to the last 24 hours all the same? `budgets.py:on_day`, `sources.py:verdict` (`late`) -/
def late (now : Int) (taken : List Taken) : List Int :=
  ((taken.filter fun t => t.said / DAY > now / DAY).map (Taken.age now)).filter (· < DAY)

def counted (now : Int) (days : List Int) : Nat := (days.filter (· == now / DAY)).length

/-- `sources.py:Fast` -/
structure Fast where
  gap : Int
  perDay : Nat
  perHour : Option Nat

def smallest : List Int → Int
  | [] => 0
  | a :: rest => rest.foldl min a

/-- `sources.py:verdict`, the first of its waits; 0: none. -/
def dayWait (f : Fast) (now : Int) (c : Counts) : Int :=
  if counted now c.days + (late now c.taken).length ≥ f.perDay then
    if counted now c.days ≥ f.perDay then DAY - now % DAY else smallest ((late now c.taken).map (DAY - ·))
  else 0

def hourWait (f : Fast) (now : Int) (c : Counts) : Int :=
  match f.perHour with
  | some n => waitFor (c.taken.map (Taken.age now)) HOUR n
  | none => 0

def gapWait (f : Fast) (now : Int) (c : Counts) : Int := waitFor (c.taken.map (Taken.age now)) f.gap 1

inductive Reply where
  | sent
  | wait (full : Bool) (ms : Int)

/-- What is kept for the next question. `sources.py:reserve`, `sites.py:take_step` -/
def prune (now : Int) (taken : List Taken) : List Taken := taken.filter fun t => t.age now < DAY

/-- `sources.py:reserve` -/
def reserve (f : Fast) (now real : Int) (c : Counts) : Reply × Counts :=
  let c := { c with taken := c.taken.map (Taken.seen now) }
  let day := dayWait f now c
  let hour := hourWait f now c
  let gap := gapWait f now c
  if day = 0 ∧ hour = 0 ∧ gap = 0 then (.sent, ⟨⟨now, now, real⟩ :: prune now c.taken, now / DAY :: c.days⟩)
  else if day = 0 ∧ hour = 0 then (.wait false gap, c)
  else (.wait true (max day hour), c)

/-- `sites.py:take_step`, for a site that is on and a run that has its page. -/
def takeStep (steps : Nat) (now real : Int) (taken : List Taken) : Reply × List Taken :=
  let taken := taken.map (Taken.seen now)
  let ages := taken.map (Taken.age now)
  let limit := min steps 200
  if waitFor ages DAY limit ≠ 0 then (.wait true (waitFor ages DAY limit), taken)
  else if waitFor ages GAP 1 ≠ 0 then (.wait false (waitFor ages GAP 1), taken)
  else (.sent, ⟨now, now, real⟩ :: prune now taken)

/-! ### Histories: time passes, somebody sets the clock back, a request is wanted -/

inductive Call where
  | pass (ms : Nat)
  | back (ms : Nat)
  | ask

/-- What was allowed: when by the watch, and what the clock said. -/
structure Sent where
  real : Int
  said : Int

structure Requests where
  clock : Int
  real : Int
  counts : Counts
  sent : List Sent -- the newest first
  last : Reply

def Requests.step (f : Fast) (s : Requests) : Call → Requests
  | .pass n => { s with clock := s.clock + n, real := s.real + n }
  | .back n => { s with clock := s.clock - n }
  | .ask =>
    match reserve f s.clock s.real s.counts with
    | (.sent, counts) => { s with counts, sent := ⟨s.real, s.clock⟩ :: s.sent, last := .sent }
    | (reply, counts) => { s with counts, last := reply }

def Requests.start (clock : Int) : Requests := ⟨clock, 0, ⟨[], []⟩, [], .sent⟩

structure Steps where
  clock : Int
  real : Int
  taken : List Taken
  sent : List Sent
  last : Reply

def Steps.step (steps : Nat) (s : Steps) : Call → Steps
  | .pass n => { s with clock := s.clock + n, real := s.real + n }
  | .back n => { s with clock := s.clock - n }
  | .ask =>
    match takeStep steps s.clock s.real s.taken with
    | (.sent, taken) => { s with taken, sent := ⟨s.real, s.clock⟩ :: s.sent, last := .sent }
    | (reply, taken) => { s with taken, last := reply }

def Steps.start (clock : Int) : Steps := ⟨clock, 0, [], [], .sent⟩

end Limits
