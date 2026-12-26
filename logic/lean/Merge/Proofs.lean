import Merge.Spec
namespace Merge

/-! ### MRG-R4 -/

/-- `p` comes to `q` over people who are all merged. -/
inductive Leads (into : Nat → Option Nat) : Nat → Nat → Prop
  | here (p : Nat) : Leads into p p
  | on {p q r : Nat} : into p = some q → Leads into q r → Leads into p r

def Ends (into : Nat → Option Nat) : Prop := ∀ p, ∃ q, Leads into p q ∧ into q = none

theorem leads_lead {into : Nat → Option Nat} {p q : Nat} (h : Leads into p q) (e : into q = none) : ∃ n, into (lead into n p) = none := by
  induction h with
  | here p => exact ⟨0, e⟩
  | on hp _ ih => obtain ⟨n, hn⟩ := ih e; exact ⟨n + 1, by simp [lead, hp, hn]⟩

/-- One person gets another next one: a way that ends either does not meet them, or it comes to them. -/
theorem leads_set {into : Nat → Option Nat} {a : Nat} {v : Option Nat} {p q : Nat} (h : Leads into p q) :
    Leads (set into a v) p q ∨ Leads (set into a v) p a := by
  induction h with
  | here p => exact .inl (.here p)
  | @on p q r hp _ ih =>
    by_cases e : p = a
    · subst e; exact .inr (.here p)
    · have step : set into a v p = some q := by simp [set, e, hp]
      exact ih.elim (fun h => .inl (.on step h)) (fun h => .inr (.on step h))

theorem leads_trans {into : Nat → Option Nat} {p q r : Nat} (h : Leads into p q) (g : Leads into q r) : Leads into p r := by
  induction h with
  | here => exact g
  | on hp _ ih => exact .on hp (ih g)

theorem ends_none {into : Nat → Option Nat} (h : Ends into) (a : Nat) : Ends (set into a none) := by
  intro p
  obtain ⟨q, hq, e⟩ := h p
  rcases leads_set (a := a) (v := none) hq with g | g
  · refine ⟨q, g, ?_⟩; unfold set; split <;> simp_all
  · exact ⟨a, g, by simp [set]⟩

theorem ends_some {into : Nat → Option Nat} (h : Ends into) {a b : Nat} (ne : a ≠ b) (hb : into b = none) : Ends (set into a (some b)) := by
  have hb' : set into a (some b) b = none := by simp [set, Ne.symm ne, hb]
  have hab : Leads (set into a (some b)) a b := .on (by simp [set]) (.here b)
  intro p
  obtain ⟨q, hq, e⟩ := h p
  rcases leads_set (a := a) (v := some b) hq with g | g
  · by_cases eq : q = a
    · subst eq; exact ⟨b, leads_trans g hab, hb'⟩
    · exact ⟨q, g, by simp [set, eq, e]⟩
  · exact ⟨b, leads_trans g hab, hb'⟩

theorem ends_step {s : State} (h : Ends s.into) (c : Call) : Ends (step s c).into := by
  cases c with
  | add p => exact h
  | give i p => exact h
  | merge a b =>
    simp only [step]; split
    · exact h
    · rename_i no
      simp only [not_or, Decidable.not_not] at no
      exact ends_some h no.1 no.2.2
  | undo k =>
    simp only [step]; split
    · split
      · exact ends_none h _
      · exact h
    · exact h

theorem ends_play (calls : List Call) : ∀ s : State, Ends s.into → Ends (play s calls).into := by
  induction calls with
  | nil => intro s h; exact h
  | cons c rest ih => intro s h; exact ih _ (ends_step h c)

theorem mrg_r4 : MRG_R4.Always := by
  intro calls _ p
  obtain ⟨q, hq, e⟩ := ends_play calls start (fun p => ⟨p, .here p, rfl⟩) p
  exact leads_lead hq e

theorem mrg_r4_reached : MRG_R4.Reached := ⟨[], trivial⟩

/-! ### MRG-R2 -/

/-- Every merge that a row went with has a number that was given out. -/
def Known (s : State) : Prop := ∀ r ∈ s.rows, ∀ w ∈ r.way, w.id < s.next

theorem home_mem {k : Nat} : ∀ {way : List Went} {owner p : Nat} {rest : List Went}, home k owner way = some (p, rest) → (∃ w ∈ way, w.id = k) ∧ ∀ w ∈ rest, w ∈ way := by
  intro way
  induction way with
  | nil => intro owner p rest h; simp [home] at h
  | cons w tail ih =>
    intro owner p rest h
    unfold home at h
    split at h
    · split at h
      · rename_i e
        simp only [Option.some.injEq, Prod.mk.injEq] at h
        exact ⟨⟨w, by simp, e⟩, fun x hx => by simp [h.2, hx]⟩
      · obtain ⟨⟨x, hx, e⟩, all⟩ := ih h
        exact ⟨⟨x, by simp [hx], e⟩, fun y hy => by simp [all y hy]⟩
    · simp at h

theorem back_way {k : Nat} {r : Row} : ∀ w ∈ (r.back k).way, w ∈ r.way := by
  intro w hw
  unfold Row.back at hw
  split at hw
  · rename_i e; exact (home_mem e).2 w hw
  · exact (List.mem_filter.1 hw).1

theorem known_step {s : State} (h : Known s) (c : Call) : Known (step s c) := by
  cases c with
  | add p =>
    intro r hr w hw
    simp only [step, List.mem_append, List.mem_singleton] at hr
    rcases hr with hr | hr
    · exact h r hr w hw
    · subst hr; simp at hw
  | give i p =>
    intro r hr w hw
    simp only [step] at hr ⊢
    obtain ⟨j, hj⟩ := List.mem_iff_getElem?.1 hr
    rw [List.getElem?_modify] at hj
    cases e : s.rows[j]? with
    | none => simp [e] at hj
    | some r' =>
      rw [e] at hj
      have : r.way = r'.way := by
        simp only [Option.map_eq_map, Option.map_some, Option.some.injEq] at hj
        subst hj; split <;> rfl
      exact h r' (List.mem_of_getElem? e) w (this ▸ hw)
  | merge a b =>
    simp only [step]; split
    · exact h
    · intro r hr w hw
      simp only [List.mem_map] at hr
      obtain ⟨r', hr', rfl⟩ := hr
      simp only [Row.go] at hw
      show w.id < s.next + 1
      split at hw
      · simp only [List.mem_cons] at hw
        rcases hw with rfl | hw
        · exact Nat.lt_succ_self _
        · exact Nat.lt_succ_of_lt (h r' hr' w hw)
      · exact Nat.lt_succ_of_lt (h r' hr' w hw)
  | undo k =>
    simp only [step]; split
    · split
      · intro r hr w hw
        simp only [List.mem_map] at hr
        obtain ⟨r', hr', rfl⟩ := hr
        exact h r' hr' w (back_way w hw)
      · exact h
    · exact h

theorem known_play (calls : List Call) : ∀ s : State, Known s → Known (play s calls) := by
  induction calls with
  | nil => intro s h; exact h
  | cons c rest ih => intro s h; exact ih _ (known_step h c)

/-- After merge `k` of `a`: the rows that were `a`'s find their way back to `a`, no other row went with it, and the merge is still there. -/
structure After (k a : Nat) (mine : Nat → Prop) (s : State) : Prop where
  later : k < s.next
  there : s.made.find? (fun m => m.id == k) = some ⟨k, a, true⟩
  way : ∀ i r, s.rows[i]? = some r → (mine i → ∃ rest, home k r.owner r.way = some (a, rest)) ∧ (¬ mine i → ∀ w ∈ r.way, w.id ≠ k)
  old : ∀ i, mine i → i < s.rows.length

theorem after_step {k a : Nat} {mine : Nat → Prop} {s : State} (h : After k a mine s) {c : Call} (hc : c.comes) : After k a mine (step s c) := by
  cases c with
  | undo _ => exact hc.elim
  | give _ _ => exact hc.elim
  | add p =>
    refine ⟨h.later, h.there, ?_, fun i hi => by simp only [step, List.length_append]; exact Nat.lt_add_right _ (h.old i hi)⟩
    intro i r hr
    simp only [step] at hr
    by_cases lt : i < s.rows.length
    · rw [List.getElem?_append_left lt] at hr; exact h.way i r hr
    · refine ⟨fun hi => absurd (h.old i hi) lt, fun _ w hw => ?_⟩
      have := List.mem_of_getElem? hr
      rw [List.getElem?_append_right (Nat.le_of_not_lt lt)] at hr
      have : r = ⟨lead s.into s.next p, []⟩ := by simpa using List.mem_of_getElem? hr
      subst this; simp at hw
  | merge c d =>
    simp only [step]; split
    · exact h
    · refine ⟨Nat.lt_succ_of_lt h.later, ?_, ?_, fun i hi => by simpa using h.old i hi⟩
      · have : (s.next == k) = false := by simpa using Nat.ne_of_gt h.later
        simp [List.find?, this, h.there]
      · intro i r hr
        simp only [List.getElem?_map, Option.map_eq_some_iff] at hr
        obtain ⟨r', hr', rfl⟩ := hr
        obtain ⟨yes, no⟩ := h.way i r' hr'
        have ne : s.next ≠ k := Nat.ne_of_gt h.later
        constructor
        · intro hi
          obtain ⟨rest, e⟩ := yes hi
          unfold Row.go; split
          · rename_i own; exact ⟨rest, by simp [home, ne, ← own, e]⟩
          · exact ⟨rest, e⟩
        · intro hi w hw
          unfold Row.go at hw; split at hw
          · simp only [List.mem_cons] at hw
            rcases hw with rfl | hw
            · exact ne
            · exact no hi w hw
          · exact no hi w hw

theorem after_play {k a : Nat} {mine : Nat → Prop} (calls : List Call) : ∀ s : State, After k a mine s → (∀ c ∈ calls, c.comes) → After k a mine (play s calls) := by
  induction calls with
  | nil => intro s h _; exact h
  | cons c rest ih => intro s h hc; exact ih _ (after_step h (hc c (by simp))) (fun x hx => hc x (by simp [hx]))

theorem mrg_r2 : MRG_R2.Always := by
  intro h ⟨ne, ha, hb, hl⟩
  have known : Known h.then_ := known_play h.before start (by intro r hr; simp [start] at hr)
  have first : After h.then_.next h.a (fun i => h.then_.owner i = some h.a) (step h.then_ (.merge h.a h.b)) := by
    have go : ¬ (h.a = h.b ∨ h.then_.into h.a ≠ none ∨ h.then_.into h.b ≠ none) := by simp [ne, ha, hb]
    have made : step h.then_ (.merge h.a h.b) = ⟨set h.then_.into h.a (some h.b), h.then_.rows.map (Row.go h.then_.next h.a h.b), ⟨h.then_.next, h.a, true⟩ :: h.then_.made, h.then_.next + 1⟩ := ite_eq_right go
    rw [made]
    refine ⟨Nat.lt_succ_self _, by simp [List.find?], ?_, ?_⟩
    · intro i r hr
      simp only [List.getElem?_map, Option.map_eq_some_iff] at hr
      obtain ⟨r', hr', rfl⟩ := hr
      simp only [State.owner, hr', Option.map_some, Option.some.injEq]
      constructor
      · intro own; exact ⟨r'.way, by simp [Row.go, own, home]⟩
      · intro own w hw
        simp only [Row.go, own, if_false] at hw
        exact Nat.ne_of_lt (known r' (List.mem_of_getElem? hr') w hw)
    · intro i hi
      simp only [State.owner, Option.map_eq_some_iff] at hi
      obtain ⟨r, hr, _⟩ := hi
      simpa using (List.getElem?_eq_some_iff.1 hr).1
  have last : After h.then_.next h.a (fun i => h.then_.owner i = some h.a) h.last := after_play h.later _ first hl
  have undone : h.undone = ⟨set h.last.into h.a none, h.last.rows.map (Row.back h.then_.next), h.last.made.map (fun x => if x.id = h.then_.next then { x with live := false } else x), h.last.next⟩ := by
    simp [Story.undone, step, last.there]
  refine ⟨by rw [undone]; simp [set], fun i => ?_⟩
  have owner : h.undone.owner i = h.last.rows[i]?.map (fun r => (r.back h.then_.next).owner) := by
    rw [undone]; simp [State.owner, Function.comp_def]
  constructor
  · intro mine
    have lt := last.old i mine
    have hr : h.last.rows[i]? = some h.last.rows[i] := List.getElem?_eq_getElem lt
    obtain ⟨rest, e⟩ := (last.way i _ hr).1 mine
    rw [owner, hr]; simp [Row.back, e]
  · intro other
    rw [owner]
    show _ = h.last.rows[i]?.map Row.owner
    cases hr : h.last.rows[i]? with
    | none => rfl
    | some r =>
      have no := (last.way i r hr).2 other
      simp only [Option.map_some, Option.some.injEq]
      unfold Row.back
      split
      · rename_i e; obtain ⟨w, hw, eq⟩ := (home_mem e).1; exact absurd eq (no w hw)
      · rfl

theorem mrg_r2_reached : MRG_R2.Reached := ⟨⟨[], 0, 1, []⟩, by simp [MRG_R2, Story.then_, play, start]⟩

end Merge
