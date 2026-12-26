import Support.Spec
namespace Support

/-! ### The formula -/

theorem formula_floor (f a : Nat) : formula f a * (20 + f + a) ≤ 100 * (10 + f) ∧ 100 * (10 + f) < (formula f a + 1) * (20 + f + a) := by
  have pos : 0 < 20 + f + a := by omega
  refine ⟨Nat.div_mul_le_self _ _, ?_⟩
  have := Nat.lt_div_mul_add (a := 100 * (10 + f)) pos
  unfold formula
  rw [Nat.add_mul]; omega

theorem formula_le (f a : Nat) : formula f a ≤ 100 := by
  unfold formula
  exact Nat.div_le_of_le_mul (by omega)

/-- More weight for it and less against it never lowers the value. -/
theorem formula_mono {f f' a a' : Nat} (hf : f ≤ f') (ha : a' ≤ a) : formula f a ≤ formula f' a' := by
  have low := (formula_floor f a).1
  have top := formula_le f a
  obtain ⟨d, rfl⟩ := Nat.exists_eq_add_of_le hf
  obtain ⟨e, rfl⟩ := Nat.exists_eq_add_of_le ha
  generalize formula f (a' + e) = v at low top
  show v ≤ 100 * (10 + (f + d)) / (20 + (f + d) + a')
  refine (Nat.le_div_iff_mul_le (by omega)).2 ?_
  have h1 : v * (20 + f + (a' + e)) = v * (20 + f + a') + v * e := by rw [← Nat.mul_add]; congr 1; omega
  have h2 : v * (20 + (f + d) + a') = v * (20 + f + a') + v * d := by rw [← Nat.mul_add]; congr 1; omega
  have h3 : v * d ≤ 100 * d := Nat.mul_le_mul_right d top
  omega

theorem total_mono (n : Nat) {f g : Nat → Nat} (h : ∀ p, f p ≤ g p) : total n f ≤ total n g := by
  unfold total
  induction List.range n with
  | nil => exact Nat.le_refl _
  | cons p rest ih => exact Nat.add_le_add (h p) ih

/-! ### One more quote -/

theorem strongest_cons (day p : Nat) (s : Bool) (q : Said) (qs : List Said) : strongest day p s qs ≤ strongest day p s (q :: qs) := by
  simp only [strongest, List.foldr_cons]; split
  · exact Nat.le_max_right _ _
  · exact Nat.le_refl _

theorem strongest_other (day p : Nat) (s : Bool) (q : Said) (qs : List Said) (h : q.against ≠ s) : strongest day p s (q :: qs) = strongest day p s qs := by
  simp [strongest, Said.of, h]

theorem stands_iff (p : Nat) (qs : List Said) : stands p qs = true ↔ ∃ q ∈ qs, q.of p false = true ∧ ∀ r ∈ qs, r.of p true = true → r.before q := by
  simp only [stands, List.any_eq_true, Bool.and_eq_true, List.all_eq_true, Bool.or_eq_true, Bool.not_eq_true', decide_eq_true_eq]
  constructor
  · rintro ⟨q, hq, a, b⟩
    exact ⟨q, hq, a, fun r hr h => (b r hr).resolve_left (by simp [h])⟩
  · rintro ⟨q, hq, a, b⟩
    refine ⟨q, hq, a, fun r hr => ?_⟩
    cases h : r.of p true
    · exact .inl rfl
    · exact .inr (b r hr h)

theorem of_side {q : Said} {p : Nat} {s : Bool} (h : q.of p s = true) : q.against = s := by
  simp only [Said.of, Bool.and_eq_true, beq_iff_eq] at h; exact h.2

/-- A quote for the claim leaves everybody for it who is for it. -/
theorem stands_for {p : Nat} {q : Said} {qs : List Said} (h : q.against = false) (s : stands p qs = true) : stands p (q :: qs) = true := by
  obtain ⟨t, ht, a, b⟩ := (stands_iff p qs).1 s
  refine (stands_iff p _).2 ⟨t, List.mem_cons_of_mem _ ht, a, fun r hr hs => ?_⟩
  rcases List.mem_cons.1 hr with e | hr
  · subst e; have := of_side hs; simp_all
  · exact b r hr hs

/-- After a quote against the claim nobody is for it who was not before. -/
theorem stands_against {p : Nat} {q : Said} {qs : List Said} (h : q.against = true) (s : stands p (q :: qs) = true) : stands p qs = true := by
  obtain ⟨t, ht, a, b⟩ := (stands_iff p _).1 s
  refine (stands_iff p qs).2 ⟨t, ?_, a, fun r hr hs => b r (List.mem_cons_of_mem _ hr) hs⟩
  rcases List.mem_cons.1 ht with e | ht
  · subst e; have := of_side a; simp_all
  · exact ht

theorem more_for (day p : Nat) {q : Said} (qs : List Said) (h : q.against = false) :
    pro day qs p ≤ pro day (q :: qs) p ∧ con day (q :: qs) p ≤ con day qs p := by
  have other := strongest_other day p true q qs (by simp [h])
  have mine := strongest_cons day p false q qs
  unfold pro con
  cases s : stands p qs
  · rw [other]; constructor
    · exact Nat.zero_le _
    · split <;> simp
  · rw [stands_for h s]; exact ⟨mine, Nat.le_refl _⟩

theorem more_against (day p : Nat) {q : Said} (qs : List Said) (h : q.against = true) :
    pro day (q :: qs) p ≤ pro day qs p ∧ con day qs p ≤ con day (q :: qs) p := by
  have other := strongest_other day p false q qs (by simp [h])
  have mine := strongest_cons day p true q qs
  unfold pro con
  cases s : stands p (q :: qs)
  · refine ⟨Nat.zero_le _, ?_⟩
    split
    · exact Nat.zero_le _
    · exact mine
  · rw [stands_against h s, other]; exact ⟨Nat.le_refl _, Nat.le_refl _⟩

/-! ### The rules -/

theorem cnf_r1 : CNF_R1.Always := by
  intro c h
  have ne : c.own.isEmpty = false := by have h' : c.own ≠ [] := h; simpa using h'
  exact ⟨formula c.F c.A, by simp [value, ne, Case.F, Case.A, Case.quotes], formula_le _ _, (formula_floor _ _).1, (formula_floor _ _).2⟩

theorem cnf_r2 : CNF_R2.Always := by
  intro c h
  have ne : c.own.isEmpty = false := by have h' : c.own ≠ [] := h; simpa using h'
  refine ⟨_, _, by simp only [value, ne]; rfl, by simp only [value, List.isEmpty_cons]; rfl, ?_⟩
  have e : all (c.more :: c.own) c.others = c.more :: all c.own c.others := rfl
  rw [e]
  cases s : c.more.against
  · exact formula_mono (total_mono _ fun p => (more_for c.day p _ s).1) (total_mono _ fun p => (more_for c.day p _ s).2)
  · exact formula_mono (total_mono _ fun p => (more_against c.day p _ s).1) (total_mono _ fun p => (more_against c.day p _ s).2)

/-- The strongest statement of a side is one of its statements, when there is any. -/
theorem strongest_is (day p : Nat) (s : Bool) (qs : List Said) (h : ∃ q ∈ qs, q.of p s = true) : ∃ q ∈ qs, q.of p s = true ∧ strongest day p s qs = q.weight day := by
  induction qs with
  | nil => obtain ⟨q, hq, _⟩ := h; cases hq
  | cons a rest ih =>
    by_cases there : ∃ q ∈ rest, q.of p s = true
    · obtain ⟨q, hq, o, e⟩ := ih there
      by_cases ha : a.of p s = true
      · by_cases big : a.weight day ≤ q.weight day
        · refine ⟨q, List.mem_cons_of_mem _ hq, o, ?_⟩
          simp only [strongest, List.foldr_cons, ha, ite_true] at e ⊢; rw [e]; exact Nat.max_eq_right big
        · refine ⟨a, List.mem_cons_self, ha, ?_⟩
          simp only [strongest, List.foldr_cons, ha, ite_true] at e ⊢; rw [e]; exact Nat.max_eq_left (by omega)
      · refine ⟨q, List.mem_cons_of_mem _ hq, o, ?_⟩
        simp only [strongest, List.foldr_cons, ha] at e ⊢; exact e
    · have zero : ∀ l : List Said, (∀ q ∈ l, ¬ q.of p s = true) → strongest day p s l = 0 := by
        intro l
        induction l with
        | nil => intro _; rfl
        | cons b l ih => intro none; simp [strongest, none b List.mem_cons_self]; exact ih fun q hq => none q (List.mem_cons_of_mem _ hq)
      obtain ⟨q, hq, o⟩ := h
      have qa : q = a := (List.mem_cons.1 hq).resolve_right fun hr => there ⟨q, hr, o⟩
      subst qa
      refine ⟨q, List.mem_cons_self, o, ?_⟩
      have z := zero rest fun r hr hs => there ⟨r, hr, hs⟩
      simp only [strongest, List.foldr_cons, o, ite_true] at z ⊢; rw [z]; exact Nat.max_eq_left (Nat.zero_le _)

theorem before_irrefl (q : Said) : ¬ q.before q := by unfold Said.before; omega
theorem before_asymm {q r : Said} (h : q.before r) : ¬ r.before q := by unfold Said.before at *; omega

theorem cnf_r3 : CNF_R3.Always := by
  rintro ⟨c, p, t⟩ ⟨mem, mine, newest⟩
  simp only at mem mine newest
  show if t.against then _ else _
  cases side : t.against
  · have o : t.of p false = true := by simp [Said.of, mine, side]
    have s : stands p c.quotes = true := by
      refine (stands_iff p _).2 ⟨t, mem, o, fun r hr hs => ?_⟩
      have rp : r.person = p := by simp only [Said.of, Bool.and_eq_true, beq_iff_eq] at hs; exact hs.1
      rcases newest r hr rp with e | b
      · subst e; have := of_side hs; simp_all
      · exact b
    simp only [con, pro, s, ite_true]
    exact ⟨trivial, strongest_is _ _ _ _ ⟨t, mem, o⟩⟩
  · have o : t.of p true = true := by simp [Said.of, mine, side]
    have s : stands p c.quotes = false := by
      cases h : stands p c.quotes
      · rfl
      · obtain ⟨q, hq, a, b⟩ := (stands_iff p _).1 h
        have qp : q.person = p := by simp only [Said.of, Bool.and_eq_true, beq_iff_eq] at a; exact a.1
        rcases newest q hq qp with e | n
        · subst e; exact absurd (b q hq o) (before_irrefl q)
        · exact absurd (b t mem o) (before_asymm n)
    simp only [con, pro, s]
    exact ⟨rfl, strongest_is _ _ _ _ ⟨t, mem, o⟩⟩

def one : Said := ⟨1, 0, 0, false, .claimed, .rule⟩
theorem cnf_r1_reached : CNF_R1.Reached := ⟨⟨1, 0, [one], [], one⟩, by show [one] ≠ []; simp⟩
theorem cnf_r2_reached : CNF_R2.Reached := ⟨⟨1, 0, [one], [], one⟩, by show [one] ≠ []; simp⟩
theorem cnf_r3_reached : CNF_R3.Reached := ⟨(⟨1, 0, [one], [], one⟩, 0, one), by simp [Case.quotes, all], rfl, by simp [Case.quotes, all]⟩

end Support
