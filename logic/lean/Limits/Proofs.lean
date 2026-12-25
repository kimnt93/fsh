import Limits.Spec
/-! Proofs of `Spec.lean`. The one idea: the age that the code gives a request is never more than the time that has really passed since then, and
every request of the last 24 real hours is still in the file. So whoever is too young by the watch is too young for the code. -/
namespace Limits

/-! ### One row -/

/-- What stays true of a row, whatever the clock does: neither of its two times makes it older than it is. -/
def Fair (clock real : Int) (t : Taken) : Prop := t.real ≤ real ∧ clock - t.said ≤ real - t.real ∧ clock - t.low ≤ real - t.real

theorem Fair.age {clock real : Int} {t : Taken} (h : Fair clock real t) : t.age clock ≤ real - t.real := by
  unfold Fair at h; unfold Taken.age; split <;> omega

theorem Fair.pass {clock real : Int} {t : Taken} (n : Nat) (h : Fair clock real t) : Fair (clock + n) (real + n) t := by
  unfold Fair at *; omega

theorem Fair.back {clock real : Int} {t : Taken} (n : Nat) (h : Fair clock real t) : Fair (clock - n) real t := by
  unfold Fair at *; omega

theorem Fair.seen {clock real : Int} {t : Taken} (h : Fair clock real t) : Fair clock real (t.seen clock) := by
  unfold Fair at *; simp only [Taken.seen]; omega

/-! ### The file and the watch -/

/-- `taken` is fair, and holds every request of the last 24 real hours. -/
structure Good (clock real : Int) (taken : List Taken) (sent : List Sent) : Prop where
  fair : ∀ t ∈ taken, Fair clock real t
  kept : ((sent.map Sent.real).filter fun r => real - r < DAY).Sublist (taken.map Taken.real)

theorem sublist_of_imp {α : Type} {p q : α → Bool} (l : List α) (h : ∀ a ∈ l, p a → q a) : (l.filter p).Sublist (l.filter q) := by
  have : l.filter p = (l.filter q).filter p := by
    rw [List.filter_filter]
    apply List.filter_congr
    intro a mem
    cases hp : p a <;> simp
    exact h a mem hp
  rw [this]
  exact List.filter_sublist

theorem Good.pass {clock real : Int} {taken : List Taken} {sent : List Sent} (n : Nat) (g : Good clock real taken sent) :
    Good (clock + n) (real + n) taken sent :=
  ⟨fun t mem => (g.fair t mem).pass n,
    (sublist_of_imp _ fun a _ h => by simp only [decide_eq_true_eq] at *; omega).trans g.kept⟩

theorem Good.back {clock real : Int} {taken : List Taken} {sent : List Sent} (n : Nat) (g : Good clock real taken sent) :
    Good (clock - n) real taken sent :=
  ⟨fun t mem => (g.fair t mem).back n, g.kept⟩

theorem Good.seen {clock real : Int} {taken : List Taken} {sent : List Sent} (g : Good clock real taken sent) :
    Good clock real (taken.map (Taken.seen clock)) sent := by
  refine ⟨fun t mem => ?_, ?_⟩
  · obtain ⟨u, there, rfl⟩ := List.mem_map.mp mem
    exact (g.fair u there).seen
  · have : (taken.map (Taken.seen clock)).map Taken.real = taken.map Taken.real := by
      rw [List.map_map]; rfl
    rw [this]; exact g.kept

theorem Good.prune {clock real : Int} {taken : List Taken} {sent : List Sent} (g : Good clock real taken sent) :
    Good clock real (prune clock taken) sent := by
  refine ⟨fun t mem => g.fair t ((List.mem_filter.mp mem).1), ?_⟩
  have own := g.kept.filter fun r => decide (real - r < DAY)
  rw [List.filter_filter] at own
  simp only [Bool.and_self] at own
  refine own.trans ?_
  rw [List.filter_map]
  refine (sublist_of_imp taken fun t mem h => ?_).map _
  have := (g.fair t mem).age
  simp only [Function.comp, decide_eq_true_eq] at *
  omega

theorem Good.add {clock real : Int} {taken : List Taken} {sent : List Sent} (g : Good clock real taken sent) :
    Good clock real (⟨clock, clock, real⟩ :: taken) (⟨real, clock⟩ :: sent) := by
  refine ⟨fun t mem => ?_, ?_⟩
  · rcases List.mem_cons.mp mem with rfl | old
    · unfold Fair; simp
    · exact g.fair t old
  · have new : real - real < DAY := by simp [DAY]
    simp only [List.map_cons, List.filter_cons, new, decide_true, ite_true]
    exact g.kept.cons_cons _

/-- Whoever is younger than `span` by the watch is younger for the code too. -/
theorem Good.few {clock real : Int} {taken : List Taken} {sent : List Sent} (g : Good clock real taken sent) {span : Int} (short : span ≤ DAY) :
    (sent.filter fun s => real - s.real < span).length ≤ ((taken.map (Taken.age clock)).filter (· < span)).length := by
  have here : ((sent.map Sent.real).filter fun r => real - r < span).Sublist ((taken.map Taken.real).filter fun r => real - r < span) := by
    have := g.kept.filter fun r => decide (real - r < span)
    rw [List.filter_filter] at this
    refine List.Sublist.trans ?_ this
    apply sublist_of_imp
    intro a _ h
    simp only [Bool.and_eq_true, decide_eq_true_eq] at *
    omega
  have one := here.length_le
  rw [List.filter_map, List.filter_map, List.length_map, List.length_map] at one
  have two : (taken.filter ((fun r => decide (real - r < span)) ∘ Taken.real)).length ≤ (taken.filter ((fun a => decide (a < span)) ∘ Taken.age clock)).length := by
    refine (sublist_of_imp taken fun t mem h => ?_).length_le
    have := (g.fair t mem).age
    simp only [Function.comp, decide_eq_true_eq] at *
    omega
  rw [List.filter_map, List.length_map]
  exact Nat.le_trans one two

/-- No wait: fewer than `limit` are younger than the window. -/
theorem room {ages : List Int} {window : Int} {limit : Nat} (pos : 0 < limit) (h : waitFor ages window limit = 0) :
    (ages.filter (· < window)).length < limit := by
  unfold waitFor at h
  split at h
  · rename_i a found
    have mem := List.mem_mergeSort.mp (List.mem_of_getElem? found)
    have := (List.mem_filter.mp mem).2
    simp only [decide_eq_true_eq] at this
    omega
  · rename_i none
    have := List.getElem?_eq_none_iff.mp none
    rw [List.length_mergeSort] at this
    omega

theorem Good.apart {clock real : Int} {taken : List Taken} {sent : List Sent} (g : Good clock real taken sent) {gap : Int} (short : gap ≤ DAY)
    (h : waitFor (taken.map (Taken.age clock)) gap 1 = 0) : ∀ s ∈ sent, real - s.real ≥ gap := by
  intro s mem
  have none := Nat.lt_of_le_of_lt (g.few short) (room (by omega) h)
  have empty : (sent.filter fun s => decide (real - s.real < gap)) = [] := List.eq_nil_of_length_eq_zero (by omega)
  have := List.filter_eq_nil_iff.mp empty s mem
  simp only [decide_eq_true_eq] at this
  omega

/-! ### Requests to a source -/

structure RequestsHold (f : Fast) (s : Requests) : Prop where
  good : Good s.clock s.real s.counts.taken s.sent
  gaps : 0 < f.gap ∧ f.gap ≤ DAY → s.sent.Pairwise fun later earlier => later.real - earlier.real ≥ f.gap
  days : s.counts.days = s.sent.map fun x => x.said / DAY
  full : ∀ day, (s.sent.filter fun x => x.said / DAY == day).length ≤ f.perDay

theorem counted_lt {f : Fast} {now : Int} {c : Counts} (h : dayWait f now c = 0) : counted now c.days < f.perDay := by
  unfold dayWait at h
  have : 0 < DAY - now % DAY := by simp only [DAY]; omega
  split at h
  · split at h <;> omega
  · omega

theorem requests_step (f : Fast) (s : Requests) (c : Call) (h : RequestsHold f s) : RequestsHold f (s.step f c) := by
  cases c with
  | pass n => exact ⟨h.good.pass n, h.gaps, h.days, h.full⟩
  | back n => exact ⟨h.good.back n, h.gaps, h.days, h.full⟩
  | ask =>
    simp only [Requests.step, reserve]
    have seen := h.good.seen
    split
    · rename_i eq
      split at eq
      · rename_i free
        obtain ⟨day, _, gap⟩ := free
        injection eq with _ eq
        subst eq
        refine ⟨seen.prune.add, fun span => ?_, by simp [h.days], fun d => ?_⟩
        · exact List.pairwise_cons.mpr ⟨seen.apart span.2 gap, h.gaps span⟩
        · have few := counted_lt day
          simp only [List.filter_cons]
          split
          · rename_i same
            have same : s.clock / DAY = d := by simpa using same
            simp only [counted, h.days, List.filter_map, List.length_map, Function.comp_def, same] at few
            simp only [List.length_cons]
            omega
          · exact h.full d
      · split at eq <;> simp at eq
    · rename_i eq
      split at eq
      · simp_all
      · split at eq <;> (injection eq with _ eq; subst eq; exact ⟨seen, h.gaps, h.days, h.full⟩)

theorem requests_play (f : Fast) (calls : List Call) : ∀ s, RequestsHold f s → RequestsHold f (calls.foldl (Requests.step f) s) := by
  induction calls with
  | nil => exact fun _ h => h
  | cons c rest keeps => exact fun s h => keeps _ (requests_step f s c h)

theorem requests_hold (h : RequestStory) : RequestsHold h.fast (h.calls.foldl (Requests.step h.fast) (Requests.start h.clock)) :=
  requests_play _ _ _ ⟨⟨by simp [Requests.start], by simp [Requests.start]⟩, by simp [Requests.start], by simp [Requests.start], by simp [Requests.start]⟩

theorem src_r1 : SRC_R1.Always := fun h applies => (requests_hold h).gaps applies
theorem src_r2 : SRC_R2.Always := fun h _ => (requests_hold h).full

/-! ### Steps on a site -/

structure StepsHold (steps : Nat) (s : Steps) : Prop where
  good : Good s.clock s.real s.taken s.sent
  gaps : s.sent.Pairwise fun later earlier => later.real - earlier.real ≥ GAP
  full : 0 < steps → ∀ start : Int, (s.sent.filter fun x => decide (start ≤ x.real ∧ x.real < start + DAY)).length ≤ min steps 200

theorem steps_step (steps : Nat) (s : Steps) (c : Call) (h : StepsHold steps s) : StepsHold steps (s.step steps c) := by
  cases c with
  | pass n => exact ⟨h.good.pass n, h.gaps, h.full⟩
  | back n => exact ⟨h.good.back n, h.gaps, h.full⟩
  | ask =>
    simp only [Steps.step, takeStep]
    have seen := h.good.seen
    split
    · rename_i eq
      split at eq
      · simp at eq
      · rename_i day
        split at eq
        · simp at eq
        · rename_i gap
          injection eq with _ eq
          subst eq
          refine ⟨seen.prune.add, List.pairwise_cons.mpr ⟨seen.apart (by simp [GAP, DAY]) (by omega), h.gaps⟩, fun pos start => ?_⟩
          have few := Nat.lt_of_le_of_lt (seen.few (Int.le_refl DAY)) (room (limit := min steps 200) (by omega) (by omega))
          simp only [List.filter_cons]
          split
          · rename_i inside
            simp only [decide_eq_true_eq] at inside
            have : (s.sent.filter fun x => decide (start ≤ x.real ∧ x.real < start + DAY)).length ≤ (s.sent.filter fun x => decide (s.real - x.real < DAY)).length := by
              refine (sublist_of_imp _ fun x _ both => ?_).length_le
              simp only [decide_eq_true_eq] at *
              omega
            simp only [List.length_cons]
            omega
          · exact h.full pos start
    · rename_i eq
      split at eq
      · injection eq with _ eq
        subst eq
        exact ⟨seen, h.gaps, h.full⟩
      · split at eq
        · injection eq with _ eq
          subst eq
          exact ⟨seen, h.gaps, h.full⟩
        · simp_all

theorem steps_play (steps : Nat) (calls : List Call) : ∀ s, StepsHold steps s → StepsHold steps (calls.foldl (Steps.step steps) s) := by
  induction calls with
  | nil => exact fun _ h => h
  | cons c rest keeps => exact fun s h => keeps _ (steps_step steps s c h)

theorem steps_hold (h : StepStory) : StepsHold h.steps (h.calls.foldl (Steps.step h.steps) (Steps.start h.clock)) :=
  steps_play _ _ _ ⟨⟨by simp [Steps.start], by simp [Steps.start]⟩, by simp [Steps.start], by simp [Steps.start]⟩

theorem sit_r2 : SIT_R2.Always := fun h applies => (steps_hold h).full applies
theorem sit_r3 : SIT_R3.Always := fun h _ => (steps_hold h).gaps

/-! ### Each rule is about something -/

theorem src_r1_reached : SRC_R1.Reached := ⟨⟨⟨3000, 1000, none⟩, 0, [.ask, .pass 3000, .ask]⟩, by simp [SRC_R1]⟩
theorem src_r2_reached : SRC_R2.Reached := ⟨⟨⟨3000, 1000, none⟩, 0, [.ask]⟩, trivial⟩
theorem sit_r2_reached : SIT_R2.Reached := ⟨⟨60, 0, [.ask]⟩, by simp [SIT_R2]⟩
theorem sit_r3_reached : SIT_R3.Reached := ⟨⟨60, 0, [.ask, .pass 5000, .ask]⟩, trivial⟩

end Limits
