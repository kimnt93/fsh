import Limits.Model
import Lean.Data.Json
/-! Answers shared cases with the model, in the same form as `logic/limits_adapter.py`: one JSON object per line. `limitsmodel steps` is about a
site, `limitsmodel requests` about a source. -/
open Lean Limits

/-- One call, or the many of a `burst`. -/
def call (j : Json) : Except String (List Call) := do
  let what ← (← j.getArrVal? 0).getStr?
  let n ← (← j.getArrVal? 1).getNat?
  match what with
  | "pass" => return [.pass n]
  | "back" => return [.back n]
  | "ask" => return [.ask]
  | "burst" => return (List.replicate n [.pass (← (← j.getArrVal? 2).getNat?), .ask]).flatten
  | _ => throw s!"what is {what}?"

/-- 0: sent; else the wait, with a minus when a whole hour or day is full. -/
def Limits.Reply.number : Reply → Int
  | .sent => 0
  | .wait full ms => if full then -ms else ms

def Limits.Reply.text : Reply → String
  | .sent => "sent"
  | .wait full _ => if full then "full" else "gap"

def isAsk : Call → Bool
  | .ask => true
  | _ => false

/-- Every answer in its order, and the last one. -/
def replies {S : Type} (step : S → Call → S) (last : S → Reply) (start : S) (calls : List Call) : List Int × Reply :=
  let (s, out) := calls.foldl (fun (s, out) c => let s := step s c; (s, if isAsk c then (last s).number :: out else out)) (start, [])
  (out.reverse, last s)

def respond (kind line : String) : Except String Json := do
  let j ← Json.parse line
  let field (name : String) := j.getObjVal? name
  let clock ← (← field "clock").getInt?
  let calls ← (← (← field "calls").getArr?).toList.mapM call
  let calls := calls.flatten
  let (out, last) ← if kind == "steps" then
      pure (replies (Steps.step (← (← field "steps").getNat?)) Steps.last (Steps.start clock) calls)
    else do
      let hour ← (← field "per_hour").getNat?
      let fast : Fast := ⟨← (← field "gap").getInt?, ← (← field "per_day").getNat?, if hour = 0 then none else some hour⟩
      pure (replies (Requests.step fast) Requests.last (Requests.start clock) calls)
  return Json.mkObj [("outcome", .str last.text), ("answers", toJson out)]

partial def answer (kind : String) (input output : IO.FS.Stream) : IO Unit := do
  let line ← input.getLine
  if line.isEmpty then return
  match respond kind line with
  | .error problem => throw (IO.userError s!"{problem} in {line}")
  | .ok a => output.putStrLn a.compress
  answer kind input output

def main (args : List String) : IO Unit := do answer (args.headD "requests") (← IO.getStdin) (← IO.getStdout)
