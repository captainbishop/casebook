import Lean.Data.Json

open Lean

namespace Casebook

def fundingContradicted (sourceSlot targetSlot : Nat) : Bool :=
  decide (targetSlot < sourceSlot)

theorem fundingContradictedIff (sourceSlot targetSlot : Nat) :
    fundingContradicted sourceSlot targetSlot = true ↔ targetSlot < sourceSlot := by
  simp [fundingContradicted]

theorem earlierTargetRulesOutFunding {sourceSlot targetSlot : Nat} {funded : Prop}
    (fundingRequiresOrder : funded → sourceSlot ≤ targetSlot)
    (checked : fundingContradicted sourceSlot targetSlot = true) : ¬ funded := by
  have earlier := (fundingContradictedIff sourceSlot targetSlot).mp checked
  intro fundingLink
  exact Nat.not_le_of_lt earlier (fundingRequiresOrder fundingLink)

def nativeBalancesReconcile (opening closing fee : Nat) : Bool :=
  decide (closing + fee = opening)

theorem nativeBalancesReconcileIff (opening closing fee : Nat) :
    nativeBalancesReconcile opening closing fee = true ↔ closing + fee = opening := by
  simp [nativeBalancesReconcile]

def cutoffVerified (cutoff : Nat) (times : List Nat) : Bool :=
  times.all (fun time => decide (time ≤ cutoff))

theorem cutoffVerifiedIff (cutoff : Nat) (times : List Nat) :
    cutoffVerified cutoff times = true ↔ ∀ time ∈ times, time ≤ cutoff := by
  simp [cutoffVerified]

def signedSumVerified (terms : List Int) (value : Int) : Bool :=
  decide (terms.sum = value)

theorem signedSumVerifiedIff (terms : List Int) (value : Int) :
    signedSumVerified terms value = true ↔ terms.sum = value := by
  simp [signedSumVerified]

def roundCents (value : Int) (unitsPerDollar : Nat) : Int :=
  let numerator := value.natAbs * 100
  let whole := numerator / unitsPerDollar
  let twiceRemainder := 2 * (numerator % unitsPerDollar)
  let rounded := if twiceRemainder < unitsPerDollar then whole
    else if unitsPerDollar < twiceRemainder then whole + 1 else whole + whole % 2
  if value < 0 then -(Int.ofNat rounded) else Int.ofNat rounded

def flowVerified (terms : List Int) (unitsPerDollar : Nat) (cents : Int) : Bool :=
  decide (0 < unitsPerDollar ∧ roundCents terms.sum unitsPerDollar = cents)

theorem flowVerifiedIff (terms : List Int) (unitsPerDollar : Nat) (cents : Int) :
    flowVerified terms unitsPerDollar cents = true ↔
      0 < unitsPerDollar ∧ roundCents terms.sum unitsPerDollar = cents := by
  simp [flowVerified]

def ownerCountVerified (owners : List String) (count : Nat) : Bool :=
  decide (owners.eraseDups.length = count)

theorem ownerCountVerifiedIff (owners : List String) (count : Nat) :
    ownerCountVerified owners count = true ↔ owners.eraseDups.length = count := by
  simp [ownerCountVerified]

structure TransferHop where
  source : String
  destination : String
  asset : String
  signature : String
  slot : Nat
  outer : Nat
  inner : Nat
  atomic : Nat
  deriving FromJson

abbrev BeforeInstruction (first second : TransferHop) : Prop :=
  first.outer < second.outer ∨ (first.outer = second.outer ∧ first.inner < second.inner)

abbrev Joins (first second : TransferHop) : Prop :=
  first.destination = second.source ∧ first.asset = second.asset ∧ 0 < second.atomic

abbrev OrderedHop (first second : TransferHop) : Prop :=
  Joins first second ∧
    if first.signature = second.signature then first.slot = second.slot ∧ BeforeInstruction first second
    else first.slot < second.slot

abbrev PossibleHop (first second : TransferHop) : Prop :=
  Joins first second ∧
    if first.signature = second.signature then first.slot = second.slot ∧ BeforeInstruction first second
    else first.slot ≤ second.slot

def follows (step : TransferHop → TransferHop → Bool) (first : TransferHop) : List TransferHop → Bool
  | [] => true
  | next :: rest => step first next && follows step next rest

def orderedHops (first : TransferHop) : List TransferHop → Prop
  | [] => True
  | next :: rest => OrderedHop first next ∧ orderedHops next rest

theorem followsOrderedIff (first : TransferHop) (rest : List TransferHop) :
    follows (fun a b => decide (OrderedHop a b)) first rest = true ↔ orderedHops first rest := by
  induction rest generalizing first with
  | nil => simp [follows, orderedHops]
  | cons next tail ih =>
    simp only [follows, orderedHops, Bool.and_eq_true, decide_eq_true_eq, ih]

def routeVerified : List TransferHop → Bool
  | [] => false
  | first :: rest => decide (0 < first.atomic) && follows (fun a b => decide (OrderedHop a b)) first rest

theorem routeVerifiedIff (first : TransferHop) (rest : List TransferHop) :
    routeVerified (first :: rest) = true ↔ 0 < first.atomic ∧ orderedHops first rest := by
  simp only [routeVerified, Bool.and_eq_true, decide_eq_true_eq, followsOrderedIff]

def routeVerdict (hops : List TransferHop) : String :=
  if routeVerified hops then "verified"
  else match hops with
    | first :: rest =>
      if decide (0 < first.atomic) && follows (fun a b => decide (PossibleHop a b)) first rest
        then "unresolved" else "contradicted"
    | [] => "unresolved"

def verdict (result : Bool) : String :=
  if result then "verified" else "contradicted"

def checkClaim (claim : Json) : Except String String := do
  match ← claim.getObjValAs? String "kind" with
  | "cutoff" =>
    return verdict (cutoffVerified (← claim.getObjValAs? Nat "cutoff") (← claim.getObjValAs? (List Nat) "times"))
  | "sum" =>
    return verdict (signedSumVerified (← claim.getObjValAs? (List Int) "terms") (← claim.getObjValAs? Int "value"))
  | "flow" =>
    return verdict (flowVerified (← claim.getObjValAs? (List Int) "terms")
      (← claim.getObjValAs? Nat "unitsPerDollar") (← claim.getObjValAs? Int "cents"))
  | "owner_count" =>
    return verdict (ownerCountVerified (← claim.getObjValAs? (List String) "owners") (← claim.getObjValAs? Nat "count"))
  | "route" =>
    return routeVerdict (← claim.getObjValAs? (List TransferHop) "hops")
  | _ => throw "Unknown evidence claim."

end Casebook

def main (args : List String) : IO Unit := do
  match args with
  | ["funding", source, target] =>
    let some sourceSlot := source.toNat? | throw (IO.userError "Expected a natural source slot.")
    let some targetSlot := target.toNat? | throw (IO.userError "Expected a natural target slot.")
    IO.println (if Casebook.fundingContradicted sourceSlot targetSlot then "contradicted" else "unresolved")
  | ["balance", before, after, transactionFee] =>
    let some opening := before.toNat? | throw (IO.userError "Expected a natural opening balance.")
    let some closing := after.toNat? | throw (IO.userError "Expected a natural closing balance.")
    let some fee := transactionFee.toNat? | throw (IO.userError "Expected a natural transaction fee.")
    IO.println (if Casebook.nativeBalancesReconcile opening closing fee then "reconciled" else "different")
  | ["claims"] =>
    let line ← (← IO.getStdin).getLine
    let result := do
      let claims ← (← Json.parse line).getArr?
      claims.mapM Casebook.checkClaim
    match result with
    | .ok statuses => IO.println (toJson statuses).compress
    | .error message => throw (IO.userError message)
  | _ => throw (IO.userError "Use funding SOURCE_SLOT TARGET_SLOT, balance OPENING CLOSING FEE, or claims.")
