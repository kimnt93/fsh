import Limits.Rule
import Limits.Model
/-! What the limits promise: contract C4 and C9 of the plan, issue 12. Statements only.

They are about `sent`: when each request really started, by a watch that nobody can set, and what the clock of the computer said then. That clock may
be set back at any time, by any amount. Set ahead, it counts as time that has passed: the program cannot tell the two apart. -/
namespace Limits

/-- A source, what the clock says at first, and everything that happens. -/
structure RequestStory where
  fast : Fast
  clock : Int
  calls : List Call

def RequestStory.sent (h : RequestStory) : List Sent := (h.calls.foldl (Requests.step h.fast) (Requests.start h.clock)).sent

/-- A site with its steps, what the clock says at first, and everything that happens. -/
structure StepStory where
  steps : Nat
  clock : Int
  calls : List Call

def StepStory.sent (h : StepStory) : List Sent := (h.calls.foldl (Steps.step h.steps) (Steps.start h.clock)).sent

/-- SRC-R1: any two requests to one source start at least its gap apart. The list of sources allows gaps of up to a day. -/
def SRC_R1 : Rule RequestStory where
  applies h := 0 < h.fast.gap ∧ h.fast.gap ≤ 86400000
  holds h := h.sent.Pairwise fun later earlier => later.real - earlier.real ≥ h.fast.gap

/-- SRC-R2: on no UTC day of the clock are there more requests than the day of the source allows. -/
def SRC_R2 : Rule RequestStory where
  applies _ := True
  holds h := ∀ day : Int, (h.sent.filter fun s => s.said / 86400000 == day).length ≤ h.fast.perDay

/-- SIT-R2: in any 24 hours, wherever they begin, at most the steps of the site, and never more than 200. -/
def SIT_R2 : Rule StepStory where
  applies h := 0 < h.steps
  holds h := ∀ start : Int, (h.sent.filter fun s => decide (start ≤ s.real ∧ s.real < start + 86400000)).length ≤ min h.steps 200

/-- SIT-R3: any two steps on a site start at least five seconds apart. -/
def SIT_R3 : Rule StepStory where
  applies _ := True
  holds h := h.sent.Pairwise fun later earlier => later.real - earlier.real ≥ 5000

end Limits
