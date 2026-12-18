import Std

/- CPU model of the 24Q/8KV head mapping and the payload and scale regions of
   one Astral KV8 allocation. Offsets are bytes. It models the indexing formulas. -/
namespace Inkling.K20

def queryHead (kvHead subHead : Nat) : Nat := 3 * kvHead + subHead

theorem groupedHead (kvHead subHead : Nat) (hk : kvHead < 8) (hs : subHead < 3) :
    queryHead kvHead subHead < 24 ∧ queryHead kvHead subHead / 3 = kvHead ∧
    queryHead kvHead subHead % 3 = subHead := by
  unfold queryHead
  omega

theorem allHeadsCovered (h : Nat) (hh : h < 24) :
    h / 3 < 8 ∧ h % 3 < 3 ∧ queryHead (h / 3) (h % 3) = h := by
  unfold queryHead
  omega

def physicalRow (pos rows : Nat) : Nat := if pos < rows then pos else pos % rows

theorem rowInRange (pos rows : Nat) (hr : 0 < rows) : physicalRow pos rows < rows := by
  unfold physicalRow
  split
  · assumption
  · exact Nat.mod_lt pos hr

-- kv_cache_len(1024, 8, rows, true) counts u16 elements for one of K and V.
def kv8Bytes (rows : Nat) : Nat := rows * (1024 / 2 + 2 * 8) * 2

theorem kv8ByteRanges (rows r h d : Nat) (hr : r < rows) (hh : h < 8) (hd : d < 128) :
    r * 1024 + h * 128 + d < rows * 1024 ∧
    rows * 1024 ≤ rows * 1024 + (r * 8 + h) * 4 ∧
    rows * 1024 + (r * 8 + h) * 4 + 3 < kv8Bytes rows := by
  unfold kv8Bytes
  omega

#print axioms groupedHead
#print axioms allHeadsCovered
#print axioms rowInRange
#print axioms kv8ByteRanges
end Inkling.K20
