import Limits.Model
import Merge.Model
import Support.Model
import Lean.Data.Json
/-! Answers shared cases with the model, in the same form as the adapters in `logic/`: one JSON object per line. `limitsmodel steps` is about a
site, `requests` about a source, `merges` about people who are merged, `support`
about the number of a card. -/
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

/-- A history of merges: whose each row is at the end, and to whom each of the five people leads. -/
def respondMerges (line : String) : Except String Json := do
  let j ← Json.parse line
  let calls ← (← (← j.getObjVal? "calls").getArr?).toList.mapM fun c => do
    let n (i : Nat) : Except String Nat := do (← c.getArrVal? i).getNat?
    match ← (← c.getArrVal? 0).getStr? with
    | "add" => return Merge.Call.add (← n 1)
    | "merge" => return Merge.Call.merge (← n 1) (← n 2)
    | "undo" => return Merge.Call.undo (← n 1)
    | "give" => return Merge.Call.give (← n 1) (← n 2)
    | what => throw s!"what is {what}?"
  let (s, last) := calls.foldl (fun (s, _) c =>
    let t := Merge.step s c
    let ownersOf (x : Merge.State) := x.rows.map Merge.Row.owner
    (t, match c with
      | .merge .. => if t.next == s.next then "refused" else "merged"
      | .undo _ => if (t.made.filter (·.live)).length == (s.made.filter (·.live)).length then "nothing" else if ownersOf s == ownersOf t then "undone" else "moved back"
      | _ => "row")) (Merge.start, "row")
  return Json.mkObj [("outcome", .str last), ("owners", toJson (s.rows.map Merge.Row.owner)), ("leads", toJson ((List.range 5).map (Merge.lead s.into s.next)))]

/-- The support of a card on a day. A quote: number, day, person (0: not settled), against, level, kind. -/
def respondSupport (line : String) : Except String Json := do
  let j ← Json.parse line
  let quote (q : Json) : Except String Support.Said := do
    let n (i : Nat) : Except String Int := do (← q.getArrVal? i).getInt?
    let level ← match ← (← q.getArrVal? 4).getStr? with
      | "anecdotal" => pure .anecdotal
      | "claimed" => pure .claimed
      | "backtested" => pure .backtested
      | "audited" => pure .audited
      | what => throw s!"what is {what}?"
    let kind ← match ← (← q.getArrVal? 5).getStr? with
      | "definition" => pure .definition
      | "mechanism" => pure .mechanism
      | "metric" => pure .metric
      | "rule" => pure .rule
      | "setup" => pure .setup
      | "practice" => pure .practice
      | "observation" => pure .observation
      | what => throw s!"what is {what}?"
    return ⟨(← n 0).toNat, (← n 1).toNat, (← n 2).toNat, (← n 3) == 1, level, kind⟩
  let quotes (j : Json) : Except String (List Support.Said) := do (← j.getArr?).toList.mapM quote
  let own ← quotes (← j.getObjVal? "own")
  let others ← (← (← j.getObjVal? "others").getArr?).toList.mapM quotes
  let day ← (← j.getObjVal? "day").getNat?
  let every := Support.all own others
  let (pro, con) := (Support.total 6 (Support.pro day every), Support.total 6 (Support.con day every))
  let value := Support.value 6 day own others
  let outcome := match value with
    | none => "none"
    | some v => if v > 50 then "for" else if v < 50 then "against" else "even"
  return Json.mkObj [("outcome", .str outcome), ("value", toJson value), ("for", toJson pro), ("against", toJson con)]

partial def answer (kind : String) (input output : IO.FS.Stream) : IO Unit := do
  let line ← input.getLine
  if line.isEmpty then return
  match if kind == "merges" then respondMerges line else if kind == "support" then respondSupport line else respond kind line with
  | .error problem => throw (IO.userError s!"{problem} in {line}")
  | .ok a => output.putStrLn a.compress
  answer kind input output

def main (args : List String) : IO Unit := do answer (args.headD "requests") (← IO.getStdin) (← IO.getStdout)
