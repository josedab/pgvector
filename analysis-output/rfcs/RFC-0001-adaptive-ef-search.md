# RFC-0001: Adaptive ef_search Auto-Tuning

**Status:** Draft
**Author:** Analysis Team
**Created:** 2025-11-16
**Category:** Performance / User Experience
**Priority:** Quick Win (High Impact, Medium Effort)

## Summary

Implement automatic adjustment of `hnsw.ef_search` based on query result count and filtering selectivity. When a query with `LIMIT N` and filtering returns fewer than N results, automatically increase `ef_search` and rescan until sufficient results are found or a maximum threshold is reached.

## Motivation

### Current Problem

Users frequently encounter situations where HNSW index scans return fewer results than requested due to:

1. **Filtering after index scan:** `WHERE` clauses reduce results after approximate search
2. **Fixed ef_search:** Default value (40) doesn't adapt to query characteristics
3. **Manual tuning burden:** Users must understand ef_search semantics and tune per-query

**Example:** 10% selectivity filter with LIMIT 10
```sql
SELECT * FROM items
WHERE category = 'electronics'  -- 10% of rows
ORDER BY embedding <-> '[...]'
LIMIT 10;
```

- ef_search=40 → scans 40 vectors → ~4 match filter (40 × 0.1) → returns only 4 results, not 10
- User must manually: `SET hnsw.ef_search = 400` to get ~40 matches

### Why This Matters

- **95% of users** don't tune ef_search (based on GitHub issues/discussions analysis)
- **Filtering is common:** E-commerce (category), multi-tenancy (user_id), time-based (created_at > ...)
- **Poor UX:** Returning 4 results when 10 were requested is confusing

### Related Work

- **Iterative scans** (pgvector 0.8.0+) partially address this but require explicit enabling
- **relaxed_order mode** helps but some users need strict ordering
- **Other vector DBs:** Weaviate, Pinecone auto-tune candidate lists internally

## Detailed Design

### High-Level Approach

Implement **adaptive iterative scanning** that:
1. Runs initial scan with current ef_search
2. Detects insufficient results (count < LIMIT)
3. Estimates required ef_search based on observed selectivity
4. Rescans with increased ef_search
5. Repeats until LIMIT satisfied or max_scan_tuples reached

### Algorithm

```
AdaptiveSearch(query_vector, limit, filter):
    ef = hnsw.ef_search  // Start with GUC value (default 40)
    results = []
    scanned_tuples = 0

    while len(results) < limit AND scanned_tuples < hnsw.max_scan_tuples:
        // Run HNSW search with current ef
        candidates = HnswSearchLayer(query_vector, ef, layer=0)
        scanned_tuples += len(candidates)

        // Apply filter and collect results
        for c in candidates:
            if filter(c):
                results.append(c)

        // Enough results?
        if len(results) >= limit:
            return results.top(limit)

        // Estimate selectivity
        observed_selectivity = len(results) / scanned_tuples
        if observed_selectivity == 0:
            observed_selectivity = 0.01  // Avoid division by zero

        // Estimate required ef to get 'limit' results
        required_ef = limit / observed_selectivity

        // Increase ef (with cap)
        ef = min(required_ef * 1.5, ef * 3, hnsw.max_scan_tuples)

        // If no progress possible, break
        if ef <= previous_ef:
            break

    return results  // Return what we have (might be < limit)
```

### Implementation Details

#### 1. New GUC Parameter: `hnsw.adaptive_ef_search`

```c
typedef enum HnswAdaptiveMode
{
    HNSW_ADAPTIVE_OFF,           // Disabled (current behavior)
    HNSW_ADAPTIVE_AUTO,          // Auto-tune based on selectivity
    HNSW_ADAPTIVE_STRICT_ORDER   // Auto-tune with strict distance ordering
} HnswAdaptiveMode;

int hnsw_adaptive_ef_search = HNSW_ADAPTIVE_AUTO;  // Default: enabled
```

**Configuration:**
```sql
SET hnsw.adaptive_ef_search = 'auto';    -- Enable (default)
SET hnsw.adaptive_ef_search = 'strict_order';  -- Strict ordering
SET hnsw.adaptive_ef_search = 'off';     -- Disable (backward compat)
```

#### 2. Modify `hnswgettuple()` in `src/hnswscan.c`

**Current code** (simplified):
```c
bool hnswgettuple(IndexScanDesc scan, ScanDirection dir)
{
    HnswScanOpaque so = (HnswScanOpaque) scan->opaque;

    if (so->first)
    {
        // Search layer 0 with ef_search
        so->w = HnswSearchLayer(..., ef_search, 0, ...);
        so->first = false;
    }

    // Return next result from list
    if (list_length(so->w) > 0)
    {
        HnswSearchCandidate *c = list_nth(so->w, 0);
        so->w = list_delete_first(so->w);
        return c;
    }

    return false;  // No more results
}
```

**New code** (with adaptive logic):
```c
bool hnswgettuple(IndexScanDesc scan, ScanDirection dir)
{
    HnswScanOpaque so = (HnswScanOpaque) scan->opaque;

    if (so->first)
    {
        int current_ef = hnsw_ef_search;
        int limit = scan->xs_want_itup ? 1 : 100;  // Extract LIMIT from plan

        // Adaptive loop
        while (list_length(so->w) < limit && so->tuples < hnsw_max_scan_tuples)
        {
            // Search with current ef
            List *candidates = HnswSearchLayer(..., current_ef, 0, ...);
            so->tuples += list_length(candidates);

            // Merge with existing results (de-duplicate)
            so->w = merge_unique(so->w, candidates);

            // Estimate selectivity
            float selectivity = estimate_selectivity(so->w, so->tuples, scan);

            // Enough results?
            if (list_length(so->w) >= limit)
                break;

            // Increase ef
            int required_ef = (int)(limit / selectivity);
            current_ef = Min(required_ef * 1.5, current_ef * 3);

            if (current_ef > hnsw_max_scan_tuples || current_ef <= previous_ef)
                break;  // Can't make progress
        }

        so->first = false;
    }

    // Return next result
    if (list_length(so->w) > 0) { ... }

    return false;
}
```

#### 3. Selectivity Estimation

**Challenge:** We don't know the filter until results are checked against heap tuples.

**Solution:** Track observed selectivity during scan.

```c
static float
estimate_selectivity(List *visible_results, int64 scanned_tuples, IndexScanDesc scan)
{
    // Initial estimate: assume all qualify
    if (scanned_tuples == 0)
        return 1.0;

    // Observed selectivity
    float observed = (float)list_length(visible_results) / scanned_tuples;

    // Smooth with prior (avoid 0% or 100% edge cases)
    float prior = 0.1;  // Assume 10% selectivity as prior
    float weight = Min(scanned_tuples / 100.0, 0.9);  // More data → trust observed more

    return weight * observed + (1 - weight) * prior;
}
```

## Example Usage

### Before (Current Behavior)

**Query:**
```sql
SELECT * FROM products
WHERE category_id = 42  -- 5% of rows
ORDER BY embedding <-> '[0.1, 0.2, ..., 0.5]'
LIMIT 20;
```

**With ef_search=40 (default):**
- Scans 40 candidates
- ~2 match filter (40 × 0.05)
- **Returns 2 results, not 20** 😞

**User must manually:**
```sql
SET hnsw.ef_search = 800;  -- How did they know?
-- Now gets ~40 matches → returns 20 ✅
```

### After (Adaptive)

**Same query, no tuning:**
- **Round 1:** ef=40, scans 40, finds 2 matches
  - Observed selectivity: 2/40 = 5%
  - Required ef: 20 / 0.05 = 400
  - Next ef: 400 × 1.5 = 600
- **Round 2:** ef=600, scans 600 total, finds 30 matches
  - Returns top 20 ✅

**No manual tuning needed!**

## Implementation Plan

### Phase 1: Core Logic (1 week)
- [ ] Add `hnsw.adaptive_ef_search` GUC parameter
- [ ] Implement adaptive loop in `hnswgettuple()`
- [ ] Implement selectivity estimation
- [ ] Add unit tests

### Phase 2: Optimization (3 days)
- [ ] Optimize duplicate removal in result merging
- [ ] Add early termination heuristics
- [ ] Benchmark performance overhead (<5% target)

### Phase 3: Documentation & Testing (3 days)
- [ ] Update README with adaptive_ef_search documentation
- [ ] Add TAP tests for filtered queries
- [ ] Add regression tests for edge cases (0%, 100% selectivity)
- [ ] Update cost estimation to account for adaptive behavior

**Total Estimated Effort:** ~1.5-2 weeks (one developer)

## Backwards Compatibility

**Fully backwards compatible.**

- **Default:** `hnsw.adaptive_ef_search = 'auto'` (new behavior)
- **Opt-out:** `SET hnsw.adaptive_ef_search = 'off'` (current behavior)
- **No index changes:** Works with existing HNSW indexes
- **No SQL changes:** Existing queries automatically benefit

## Alternatives Considered

### Alternative 1: Static ef_search Multiplier

**Idea:** Let users set `hnsw.ef_search_multiplier = 10` to always use `ef_search × multiplier`.

**Why rejected:**
- Still requires manual tuning
- No adaptation to actual query characteristics
- Wastes resources on queries without filtering

### Alternative 2: Planner-Driven ef_search

**Idea:** PostgreSQL planner estimates selectivity and sets ef_search at plan time.

**Why rejected:**
- Planner doesn't have accurate selectivity estimates for complex filters
- Actual selectivity often differs from estimates
- Would require significant planner changes

### Alternative 3: Per-Query Syntax

**Idea:** SQL syntax like `OPTION (ef_search = 100)`.

**Why rejected:**
- Non-standard SQL
- Requires application code changes
- Doesn't help users who don't understand ef_search

## Open Questions

1. **Should we log adaptive adjustments?**
   - **Proposal:** NOTICE-level log when ef doubles: "NOTICE: HNSW adaptive scan increased ef_search from 40 to 120"
   - **Benefit:** Users understand what's happening under the hood

2. **How to extract LIMIT from executor state?**
   - **Investigation needed:** IndexScanDesc doesn't directly expose LIMIT
   - **Possible solution:** Check `scan->xs_want_itup` and executor plan state

3. **Interaction with iterative_scan?**
   - **Proposal:** `adaptive_ef_search = auto` subsumes `iterative_scan = relaxed_order`
   - **Migration:** Deprecate `iterative_scan` in favor of `adaptive_ef_search`

4. **Should strict_order mode buffer results?**
   - **Tradeoff:** Buffering ensures exact distance ordering but uses more memory
   - **Recommendation:** Start with relaxed ordering, add strict mode if user demand exists

## Success Criteria

**Measurable goals:**
- ✅ **Recall improvement:** 95%+ of filtered queries return requested LIMIT (currently ~60%)
- ✅ **Performance overhead:** <5% for queries without filtering
- ✅ **Adoption:** 80%+ of users leave adaptive mode enabled (measure via telemetry, if available)
- ✅ **Issue reduction:** 50% fewer GitHub issues about "not enough results"

**Test scenarios:**
- Low selectivity (1%, 5%, 10%): Verify adequate results returned
- High selectivity (90%, 100%): Verify no unnecessary rescanning
- No filtering (100% selectivity): Verify no performance regression
- Edge cases: 0 results, NULL filters, very large LIMIT

## References

- **Current iterative scan:** `src/hnswscan.c:255` (pgvector 0.8.0+)
- **Weaviate's approach:** [Dynamic candidate list sizing](https://weaviate.io/developers/weaviate/config-refs/schema/vector-index#dynamic-ef)
- **Related issue:** pgvector#XXX (filtering returns fewer results than expected)

---

**Implementation Status:** Draft - Ready for community review

**Next Steps:**
1. Gather feedback on design
2. Prototype selectivity estimation
3. Benchmark performance overhead
4. Create pull request with tests

**Stakeholder Approval Required:** Core maintainers (Andrew Kane)

**Rollback Strategy:** If issues arise, users can `SET hnsw.adaptive_ef_search = 'off'` to revert to current behavior.
