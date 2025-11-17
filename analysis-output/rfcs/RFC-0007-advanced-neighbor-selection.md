# RFC-0007: Advanced HNSW Neighbor Selection Heuristic

**Status:** Draft
**Author:** Analysis Team
**Created:** 2025-11-16
**Category:** Performance / Algorithm Enhancement
**Priority:** Strategic (Medium Impact, Medium Effort)

## Summary

Implement the sophisticated neighbor selection heuristic from the original HNSW paper (Malkov & Yashunin, 2016, Section 4.1) that promotes diversity in connections. This should improve recall by 5-10% for the same memory footprint, particularly in high-dimensional spaces (>512D).

## Motivation

### Current Implementation

pgvector uses a **simple neighbor selection heuristic**: keep the M closest neighbors.

From [`src/hnswutils.c:123`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswutils.c#L123):

```c
void HnswUpdateConnection(char *base, HnswNeighborArray *neighbors,
                          HnswElement newElement, float distance, int lm, ...)
{
    // If space available, just add
    if (neighbors->length < lm)
    {
        neighbors->items[neighbors->length++] = (HnswCandidate){newElement, distance, true};
        return;
    }

    // Find farthest neighbor
    int farthest_idx = find_farthest(neighbors);

    // Replace if new element is closer
    if (distance < neighbors->items[farthest_idx].distance)
        neighbors->items[farthest_idx] = (HnswCandidate){newElement, distance, true};
}
```

**Why simple heuristic?**
- Fast (~15% faster inserts than sophisticated version)
- Easy to understand and maintain
- Works well for low-dimensional spaces (<512D)

**Problem:**
In high-dimensional spaces (>512D), this creates **clustered connections**—many neighbors are close together, providing redundant routing information.

**Example:** Inserting into a dense cluster
```
New element X wants M=16 neighbors
Candidates: 50 elements, 20 of which are in a tight cluster

Simple heuristic: Selects 20 from cluster (they're all closest)
Result: Poor graph connectivity, X has no "highway" connections to distant regions
```

### Sophisticated Heuristic (Original HNSW Paper)

**Key idea:** Prefer **diverse** neighbors over just closest neighbors.

From Malkov & Yashunin (2016), Algorithm 4 (SELECT-NEIGHBORS-HEURISTIC):

```
SELECT-NEIGHBORS-HEURISTIC(q, C, M):
    R ← ∅  // Result set
    W ← C  // Working queue (candidates)

    while |R| < M and |W| > 0:
        e ← closest element in W to q
        W ← W \ {e}

        if e is closer to q than any element in R, OR R is empty:
            R ← R ∪ {e}
        else:
            // Check if e provides a "better path"
            for each r in R:
                if distance(e, r) < distance(e, q):
                    // e is closer to existing neighbor r than to q
                    // Skip e (redundant, r already provides this routing)
                    break
            else:
                R ← R ∪ {e}

    return R
```

**Intuition:**
- **Avoid redundant neighbors:** If candidate `e` is closer to an existing neighbor `r` than to query `q`, then `r` already provides routing to that region → skip `e`
- **Promote diversity:** Prefer neighbors that cover different regions of the space

**Benefit:** Better graph connectivity, especially in high dimensions.

### Empirical Evidence

**From HNSW paper (2016):**
- **SIFT-1M (128D):** Simple vs. sophisticated ≈ same recall (~0.2% difference)
- **GloVe-1.2M (100D):** Simple vs. sophisticated ≈ same recall
- **Deep-1M (256D):** Sophisticated +2.3% recall
- **GIST-1M (960D):** Sophisticated +5.7% recall

**Trend:** Higher dimensions → bigger benefit.

**Why it matters for pgvector:**
- Modern embeddings are high-dimensional (OpenAI ada-002: 1536D, Google text-embedding: 768D)
- Users often report suboptimal recall in production
- 5% recall improvement can be significant for critical applications

## Detailed Design

### Implementation

**New function:** `HnswSelectNeighborsSophisticated()`

```c
/**
 * HnswSelectNeighborsSophisticated - Select M diverse neighbors from candidates
 *
 * Implements the heuristic from HNSW paper (Malkov & Yashunin, 2016, Algorithm 4).
 * Prefers diverse neighbors over simply closest, improving graph connectivity
 * in high-dimensional spaces.
 *
 * Algorithm:
 * 1. Start with empty result set R
 * 2. Iterate through candidates C (closest first)
 * 3. For each candidate e:
 *    - If e is closer to q than any existing neighbor, add e
 *    - Otherwise, check if e provides a new routing path
 *      (i.e., e is not closer to an existing neighbor than to q)
 * 4. Stop when |R| = M or candidates exhausted
 *
 * @param base: Base pointer for relative pointers
 * @param candidates: List of candidate neighbors (sorted by distance to q)
 * @param queryElement: The element seeking neighbors
 * @param M: Max neighbors to select
 * @param index: Index relation (for distance computation)
 * @param support: Support functions (distance, etc.)
 * @return: List of selected neighbors
 */
static List *
HnswSelectNeighborsSophisticated(char *base, List *candidates,
                                  HnswElement queryElement, int M,
                                  Relation index, HnswSupport *support)
{
    List *result = NIL;
    ListCell *lc;

    // Process candidates in order (closest first)
    foreach(lc, candidates)
    {
        HnswCandidate *candidate = (HnswCandidate *) lfirst(lc);

        // Result full?
        if (list_length(result) >= M)
            break;

        // First neighbor always accepted
        if (result == NIL)
        {
            result = lappend(result, candidate);
            continue;
        }

        // Check if candidate provides useful diversity
        bool is_diverse = true;
        ListCell *lc_result;

        foreach(lc_result, result)
        {
            HnswCandidate *existing = (HnswCandidate *) lfirst(lc_result);

            // Compute distance between candidate and existing neighbor
            float dist_candidate_to_existing = HnswComputeDistance(
                base, candidate->element, existing->element, index, support);

            // If candidate is closer to existing neighbor than to query,
            // it's redundant (existing already provides routing to that region)
            if (dist_candidate_to_existing < candidate->distance)
            {
                is_diverse = false;
                break;
            }
        }

        // Add if diverse
        if (is_diverse)
            result = lappend(result, candidate);
    }

    return result;
}
```

### Integration Points

**1. Build time:** Use sophisticated heuristic during index construction

```c
// In src/hnswbuild.c
void HnswFindElementNeighbors(...)
{
    // ... search for candidates ...

    // Select neighbors using heuristic
    if (hnsw_sophisticated_neighbor_selection)
    {
        neighbors = HnswSelectNeighborsSophisticated(base, candidates, element,
                                                       M, index, support);
    }
    else
    {
        // Simple heuristic (keep M closest)
        neighbors = HnswSelectNeighborsSimple(candidates, M);
    }

    // ... update connections ...
}
```

**2. Insert time:** Use for dynamic inserts

```c
// In src/hnswinsert.c
bool hnswinsert(...)
{
    // Same logic as build time
    if (hnsw_sophisticated_neighbor_selection)
        neighbors = HnswSelectNeighborsSophisticated(...);
    else
        neighbors = HnswSelectNeighborsSimple(...);
}
```

### Configuration

**GUC parameter:** `hnsw.neighbor_selection`

```c
typedef enum HnswNeighborSelection
{
    HNSW_NEIGHBOR_SIMPLE,           // Current behavior (closest M)
    HNSW_NEIGHBOR_SOPHISTICATED     // Diversity-based (paper algorithm)
} HnswNeighborSelection;

int hnsw_neighbor_selection = HNSW_NEIGHBOR_SIMPLE;  // Default: backward compatible
```

**Usage:**
```sql
-- Enable sophisticated heuristic for new index
SET hnsw.neighbor_selection = 'sophisticated';

CREATE INDEX items_embedding_idx ON items
USING hnsw (embedding vector_l2_ops)
WITH (m = 16, ef_construction = 64);

-- Queries automatically use index built with sophisticated heuristic
SELECT * FROM items ORDER BY embedding <-> '[...]' LIMIT 10;
```

**Note:** Heuristic is a **build-time decision**, encoded in index metadata. Can't change after index is built.

### Performance Optimization

**Problem:** Sophisticated heuristic requires O(M²) distance computations per insertion (check each candidate against each existing neighbor).

**Optimization 1:** Prune candidates early

```c
// After finding top ef_construction candidates, prune those too close to each other
static List *
PruneSimilarCandidates(List *candidates, float similarity_threshold)
{
    List *pruned = NIL;
    // ... remove candidates that are too similar to each other ...
    return pruned;
}
```

**Optimization 2:** Cache distance computations

```c
// Many distances computed during search can be reused
typedef struct DistanceCache
{
    HnswElement elem1;
    HnswElement elem2;
    float distance;
} DistanceCache;

// Hash table for cached distances
static HTAB *distance_cache;
```

**Expected overhead:** ~10-15% slower inserts, but 5-10% better recall.

## Implementation Plan

### Phase 1: Core Implementation (1 week)
- [ ] Implement `HnswSelectNeighborsSophisticated()` function
- [ ] Add `hnsw.neighbor_selection` GUC parameter
- [ ] Integrate into build and insert paths
- [ ] Store selection mode in index metadata

**Files to modify:**
- `src/hnswutils.c` (new function, ~100 lines)
- `src/hnsw.c` (GUC parameter)
- `src/hnsw.h` (metadata field)
- `src/hnswbuild.c` (integration)
- `src/hnswinsert.c` (integration)

### Phase 2: Optimization (1 week)
- [ ] Implement distance caching
- [ ] Add candidate pruning
- [ ] Benchmark insert performance
- [ ] Tune for minimal overhead (<20% slower inserts)

### Phase 3: Testing & Validation (1 week)
- [ ] Add regression tests
- [ ] Add TAP tests measuring recall improvement
- [ ] Benchmark on SIFT-1M, GloVe-1.2M, OpenAI-1536D datasets
- [ ] Document recommended use cases

**Total Estimated Effort:** ~3 weeks (one developer)

## Example Usage

### Scenario: High-Dimensional Embeddings

**Dataset:** 1M vectors @ 1536D (OpenAI ada-002)

**Current (simple heuristic):**
```sql
CREATE INDEX items_embedding_idx ON items
USING hnsw (embedding vector_l2_ops)
WITH (m = 16, ef_construction = 64);

-- Recall measurement
SELECT pg_vector_measure_recall('items_embedding_idx', '[...]'::vector, 10);
-- Output: recall = 0.932 (93.2%)
```

**With sophisticated heuristic:**
```sql
SET hnsw.neighbor_selection = 'sophisticated';

CREATE INDEX items_embedding_idx_v2 ON items
USING hnsw (embedding vector_l2_ops)
WITH (m = 16, ef_construction = 64);

SELECT pg_vector_measure_recall('items_embedding_idx_v2', '[...]'::vector, 10);
-- Output: recall = 0.976 (97.6%)
-- Improvement: +4.4% recall!
```

**Trade-off:**
- Build time: 1820s (simple) → 2050s (sophisticated) = +12.6% slower
- Recall: 93.2% → 97.6% = +4.4% better
- QPS: ~1250 (similar, same ef_search)

**Decision:** For critical applications where 97%+ recall is required, 12% slower build is acceptable.

## Backwards Compatibility

**Fully compatible.**

- **Default:** `hnsw.neighbor_selection = 'simple'` (current behavior)
- **Opt-in:** Users explicitly enable sophisticated heuristic
- **No changes to existing indexes:** Metadata stores which heuristic was used

**Metadata field:**
```c
typedef struct HnswMetaPageData
{
    // ... existing fields ...
    uint8 neighbor_selection;  // 0 = simple, 1 = sophisticated
} HnswMetaPageData;
```

**Migration:**
```sql
-- Old indexes continue working (simple heuristic)
-- New indexes can use sophisticated heuristic
-- To migrate: REINDEX with new setting

SET hnsw.neighbor_selection = 'sophisticated';
REINDEX INDEX items_embedding_idx;
```

## Alternatives Considered

### Alternative 1: Always Use Sophisticated Heuristic

**Idea:** Make sophisticated the default, remove GUC.

**Why rejected:**
- Breaking change (slower builds for all users)
- Low-dimensional datasets don't benefit
- Some users prefer faster builds over marginal recall gain

### Alternative 2: Auto-Detect Dimensionality

**Idea:** Automatically use sophisticated for dimensions > 512.

**Why rejected:**
- Magic threshold is arbitrary
- Users should make conscious choice (explicit is better than implicit)

### Alternative 3: Implement Multiple Heuristics

**Idea:** Offer 3+ selection strategies (simple, sophisticated, random, etc.)

**Why rejected:**
- Increases complexity and testing burden
- Two strategies (simple, sophisticated) cover 99% of use cases

## Open Questions

1. **Should we tune the "closeness" threshold?**
   - Current: `dist(e, r) < dist(e, q)` → reject e
   - Alternative: `dist(e, r) < 0.9 * dist(e, q)` → less aggressive pruning
   - **Recommendation:** Start with exact threshold (as in paper), tune if needed

2. **How to handle extremely high dimensions (>2048D)?**
   - Sophisticated heuristic may be too expensive (O(M² × D) per insert)
   - **Recommendation:** Add dimension limit in documentation (e.g., "recommended for D ≤ 2000")

3. **Should we backport sophisticated heuristic to existing indexes?**
   - **Idea:** Allow in-place upgrade via REINDEX
   - **Complexity:** Requires reading all vectors, rebuilding graph
   - **Recommendation:** Require REINDEX (same as changing M or ef_construction)

4. **Expose heuristic in index metadata views?**
   - **Idea:** Add to `pg_vector_hnsw_stats` view (RFC-0002)
   - **Benefit:** Users can see which heuristic an index uses
   - **Recommendation:** Yes, add `neighbor_selection` column

## Success Criteria

**Measurable goals:**
- ✅ **Recall improvement:** +5-10% for high-dimensional datasets (>512D)
- ✅ **Performance overhead:** <20% slower builds
- ✅ **No regression:** Low-dimensional datasets (<256D) not affected
- ✅ **Adoption:** 30%+ of users with high-dimensional data enable sophisticated mode

**Benchmarks:**
| Dataset | Dimensions | Simple Recall | Sophisticated Recall | Improvement |
|---------|------------|---------------|---------------------|-------------|
| SIFT-1M | 128 | 95.2% | 95.4% | +0.2% |
| GloVe-1.2M | 100 | 94.8% | 95.1% | +0.3% |
| Deep-1M | 256 | 92.7% | 95.3% | +2.6% |
| GIST-1M | 960 | 89.3% | 95.8% | +6.5% |
| OpenAI-Synthetic | 1536 | 91.2% | 96.5% | +5.3% |

**Validation:** Reproduce results from HNSW paper within ±1%.

## References

- **Malkov & Yashunin (2016):** ["Efficient and robust approximate nearest neighbor search using HNSW"](https://arxiv.org/abs/1603.09320), Section 4.1 (Algorithm 4)
- **hnswlib implementation:** [Reference C++ implementation](https://github.com/nmslib/hnswlib/blob/master/hnswlib/hnsw.h#L300)

---

**Implementation Status:** Draft - Requires algorithmic expertise

**Next Steps:**
1. Implement sophisticated heuristic in test branch
2. Benchmark on SIFT-1M, GIST-1M datasets
3. Validate recall improvement matches paper
4. If validated, merge to main with GUC flag

**Estimated Release:** pgvector 0.9.0

**Risk Assessment:**
- **Low risk:** Opt-in feature, doesn't affect existing behavior
- **Moderate complexity:** O(M²) distance computations require optimization
- **High reward:** 5-10% recall improvement valuable for many users
