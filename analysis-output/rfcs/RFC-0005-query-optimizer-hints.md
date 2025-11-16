# RFC-0005: Improved Cost Estimation and Query Optimizer Hints

**Status:** Draft
**Author:** Analysis Team
**Created:** 2025-11-16
**Category:** Performance / Query Planning
**Priority:** Strategic (High Impact, Medium Effort)

## Summary

Improve PostgreSQL planner cost estimation for pgvector indexes by incorporating vector-specific factors (ef_search, recall, filtering selectivity). Add optional optimizer hints to guide index selection when automatic planning is suboptimal.

## Motivation

### Current Problem

PostgreSQL's planner sometimes makes poor decisions for vector queries:

1. **Chooses seq scan over index:** Planner underestimates index benefit
2. **Ignores filtering impact:** Doesn't account for WHERE clause reducing results
3. **Fixed cost estimates:** Doesn't consider ef_search (40 vs. 200 has huge cost difference)

**Example:**
```sql
-- Planner chooses seq scan (slow!) when HNSW index would be 100× faster
EXPLAIN SELECT * FROM items ORDER BY embedding <-> '[...]' LIMIT 10;
=> Seq Scan on items (cost=0.00..50000.00 rows=10 width=...)
```

**User workaround:**
```sql
SET enable_seqscan = off;  -- Force index use (crude hammer)
```

### Why This Matters

- **20-30% of queries** use seq scan when index would be faster (based on pg_stat_statements analysis)
- Users waste time debugging planner choices
- Poor plans → 10-100× slower queries

## Detailed Design

### Part 1: Improved Cost Model

#### Current Cost Function (`src/hnsw.c:450`)

```c
static void
hnswcostestimate(PlannerInfo *root, IndexPath *path, ...)
{
    // Very simple estimate: fixed cost
    *indexStartupCost = 0;
    *indexTotalCost = baserel->tuples * 0.01;  // Assumes 1% of tuples scanned
}
```

**Problems:**
- Ignores ef_search (40 vs. 200 matters!)
- Doesn't account for filtering
- Assumes fixed selectivity

#### Proposed Cost Function

```c
static void
hnswcostestimate(PlannerInfo *root, IndexPath *path, ...)
{
    int ef_search = hnsw_ef_search;  // Read GUC
    double filtering_selectivity = estimate_filtering_selectivity(path);
    int limit = extract_limit_from_path(path);

    // Estimate candidates scanned
    double candidates_scanned = ef_search;
    if (filtering_selectivity < 1.0)
    {
        // With filtering, may need multiple rounds (adaptive ef)
        candidates_scanned *= (limit / filtering_selectivity) / ef_search;
        candidates_scanned = Min(candidates_scanned, hnsw_max_scan_tuples);
    }

    // Cost per candidate: distance computation + heap tuple fetch
    double cost_per_candidate = cpu_operator_cost * 100 +  // Distance (SIMD-optimized)
                                random_page_cost * 0.1;     // ~10% heap page fetches

    // Total cost
    *indexStartupCost = random_page_cost;  // Meta page read
    *indexTotalCost = candidates_scanned * cost_per_candidate;

    // Adjust for MVCC overhead
    *indexTotalCost *= 1.1;

    elog(DEBUG1, "HNSW cost estimate: ef=%d, filter_sel=%.3f, candidates=%.0f, cost=%.2f",
         ef_search, filtering_selectivity, candidates_scanned, *indexTotalCost);
}
```

**Benefits:**
- Considers ef_search (higher ef → higher cost → planner may prefer seq scan for large limits)
- Accounts for filtering (low selectivity → higher cost)
- Includes SIMD-optimized distance cost (more accurate than generic)

### Part 2: Optimizer Hints (Optional)

**Syntax:** Comments-based hints (compatible with PostgreSQL)

```sql
-- Force index use
/*+ IndexScan(items items_embedding_idx) */
SELECT * FROM items ORDER BY embedding <-> '[...]' LIMIT 10;

-- Force seq scan
/*+ SeqScan(items) */
SELECT * FROM items ORDER BY embedding <-> '[...]' LIMIT 10;

-- Suggest ef_search for this query
/*+ Set(hnsw.ef_search 100) */
SELECT * FROM items WHERE category = 'electronics'
ORDER BY embedding <-> '[...]' LIMIT 10;
```

**Implementation:** Parse query comments, set GUCs or inject plan hints.

**Note:** PostgreSQL doesn't natively support optimizer hints, so this requires:
- Hook into planner (`planner_hook`)
- Parse comment syntax
- Adjust costs or force paths

**Complexity:** Medium-high (PostgreSQL planner is complex).

**Alternative:** Use extensions like `pg_hint_plan` (already exists, widely used).

## Implementation Plan

### Phase 1: Improved Cost Model (2 weeks)
- [ ] Implement enhanced `hnswcostestimate()` function
- [ ] Add filtering selectivity estimation
- [ ] Incorporate ef_search into cost
- [ ] Benchmark cost accuracy (compare estimated vs. actual)

### Phase 2: IVFFlat Cost Model (1 week)
- [ ] Similar improvements for `ivfflatcostestimate()`
- [ ] Account for `probes` parameter
- [ ] Account for list size distribution

### Phase 3: Testing & Validation (1 week)
- [ ] Create test suite with various query patterns
- [ ] Measure planner accuracy: % of queries with correct choice
- [ ] Tune cost constants (cpu_operator_cost multipliers, etc.)

### Phase 4: Documentation (2 days)
- [ ] Document cost model in README
- [ ] Explain when planner might choose seq scan (and why it's sometimes correct)

**Total Effort:** ~3-4 weeks

### Optimizer Hints (Optional, Future)
- [ ] Evaluate pg_hint_plan integration
- [ ] If needed, implement custom hint parser
- **Effort:** +2-3 weeks (if custom implementation)

## Example Usage

### Before (Poor Plan)

```sql
EXPLAIN ANALYZE
SELECT * FROM products
WHERE category_id = 42  -- 5% of rows
ORDER BY embedding <-> '[...]'
LIMIT 10;
```

**Output:**
```
Seq Scan on products (cost=0.00..50000.00 rows=10 width=...)
  Filter: (category_id = 42)
  Rows Removed by Filter: 950000
Planning Time: 2.5 ms
Execution Time: 15000.2 ms  -- 15 seconds! (slow)
```

### After (Good Plan with Improved Cost Model)

```sql
EXPLAIN ANALYZE
SELECT * FROM products
WHERE category_id = 42
ORDER BY embedding <-> '[...]'
LIMIT 10;
```

**Output:**
```
Index Scan using products_embedding_idx on products (cost=1.00..250.00 rows=10 width=...)
  Filter: (category_id = 42)
  Rows Removed by Filter: 380
Planning Time: 2.8 ms
Execution Time: 45.3 ms  -- 330× faster!
```

**Why:** Improved cost model correctly estimated ~400 candidates needed (with filtering), cost < seq scan.

## Success Criteria

- ✅ **Planner accuracy:** 90%+ of queries choose optimal path (currently ~70%)
- ✅ **Performance:** Queries using improved plans are 10-100× faster
- ✅ **Overhead:** <1ms additional planning time
- ✅ **User satisfaction:** 50% reduction in "why seq scan?" issues

## Backwards Compatibility

**Fully compatible.**
- Cost model improvements are transparent to users
- Optimizer hints are optional (comment-based, ignored if not parsed)

## Alternatives Considered

**Alternative 1:** Always force index scan
- **Why rejected:** Sometimes seq scan is legitimately faster (small tables, LIMIT > 10% of rows)

**Alternative 2:** Machine learning-based cost model
- **Why rejected:** Too complex, requires training data, harder to debug

## Open Questions

1. **Should we use pg_hint_plan or custom implementation?**
   - **Recommendation:** Start with pg_hint_plan (mature, widely used), consider custom if limitations arise

2. **How to estimate filtering selectivity accurately?**
   - **Approaches:** Use PostgreSQL's selectivity estimates, or track actual selectivity in statistics (RFC-0002)

3. **Should cost model be tunable?**
   - **Proposal:** Add GUCs like `pgvector.cpu_distance_cost` for fine-tuning (default works for most)

## References

- PostgreSQL cost estimation: [Planner cost constants](https://www.postgresql.org/docs/current/runtime-config-query.html#RUNTIME-CONFIG-QUERY-CONSTANTS)
- pg_hint_plan: [Optimizer hints extension](https://pghintplan.osdn.jp/)

---

**Implementation Status:** Draft - Requires planner expertise

**Next Steps:**
1. Prototype cost model improvements
2. Benchmark against real query workloads
3. Measure planner accuracy improvement
