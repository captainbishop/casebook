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
  | _ => throw (IO.userError "Use funding SOURCE_SLOT TARGET_SLOT or balance OPENING CLOSING FEE.")
