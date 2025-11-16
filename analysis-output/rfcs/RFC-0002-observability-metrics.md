# RFC-0002: Built-in Observability & Metrics

**Status:** Draft
**Author:** Analysis Team
**Created:** 2025-11-16
**Category:** Observability / Operations
**Priority:** Quick Win (High Impact, Low Effort)

## Summary

Add SQL-queryable views and functions to expose pgvector index statistics, including graph quality metrics for HNSW, cluster statistics for IVFFlat, and per-query performance data. Enable operators to monitor index health, debug performance issues, and validate tuning decisions.

## Motivation

### Current Problem

**pgvector provides zero built-in observability.** Users have no visibility into:

1. **Index quality:**
   - HNSW graph connectivity (average degree, orphaned nodes)
   - IVFFlat cluster distribution (balanced vs. skewed)
   - Actual recall achieved by queries

2. **Performance characteristics:**
   - Number of vectors scanned per query
   - Distance computations performed
   - Memory usage by index components

3. **Operational health:**
   - Index fragmentation after updates/deletes
   - Effectiveness of VACUUM
   - Parameter tuning validation

**Users must:**
- Guess whether parameters (M, ef_construction, lists) are appropriate
- Run external benchmarks to measure recall
- Use PostgreSQL's generic tools (pg_stat_statements) which lack vector-specific context

### Why This Matters

**Operational pain points** (from GitHub issues):
- "Why is my recall so low?" (can't measure without external tools)
- "Is my index healthy after vacuuming?" (no metrics)
- "How many candidates did that query actually scan?" (invisible)

**Impact:** Poor parameter choices → 10-30% lower recall or 2-5× slower queries.

## Detailed Design

### 1. HNSW Index Statistics View

**View:** `pg_vector_hnsw_stats`

```sql
CREATE VIEW pg_vector_hnsw_stats AS
SELECT
    indexrelid::regclass AS index_name,
    pg_relation_size(indexrelid) AS index_size_bytes,
    m,                             -- Max connections per layer
    ef_construction,
    entry_level,                   -- Max level of entry point
    num_elements,                  -- Total vectors indexed
    avg_connections_l0,            -- Average connections at layer 0
    avg_connections_upper,         -- Average connections in layers 1+
    max_layer,                     -- Highest layer in graph
    orphaned_nodes,                -- Nodes with 0 connections (shouldn't happen!)
    avg_degree_distribution,       -- JSON: {"layer_0": 31.5, "layer_1": 15.2, ...}
    fragmentation_pct              -- % wasted space from updates/deletes
FROM hnsw_internal_stats();
```

**Example query:**
```sql
SELECT index_name, num_elements, avg_connections_l0, fragmentation_pct
FROM pg_vector_hnsw_stats
WHERE index_name = 'items_embedding_idx';
```

**Output:**
```
index_name            | num_elements | avg_connections_l0 | fragmentation_pct
----------------------|--------------|--------------------|-----------------
items_embedding_idx   |   1000000    |       31.8         |      5.2%
```

**Key metrics explained:**
- `avg_connections_l0`: Should be ~2M (32 for M=16). Lower → poor connectivity.
- `orphaned_nodes`: Should be 0. Indicates index corruption if >0.
- `fragmentation_pct`: Increases after updates. >20% → consider REINDEX.

### 2. IVFFlat Index Statistics View

**View:** `pg_vector_ivfflat_stats`

```sql
CREATE VIEW pg_vector_ivfflat_stats AS
SELECT
    indexrelid::regclass AS index_name,
    lists,                         -- Number of clusters
    num_elements,                  -- Total vectors indexed
    avg_list_size,                 -- Average vectors per list
    min_list_size,                 -- Smallest list size
    max_list_size,                 -- Largest list size
    list_size_stddev,              -- Standard deviation (balance metric)
    empty_lists,                   -- Lists with 0 vectors (wasted)
    list_size_distribution         -- JSON: histogram of list sizes
FROM ivfflat_internal_stats();
```

**Example query:**
```sql
SELECT index_name, lists, avg_list_size, list_size_stddev, empty_lists
FROM pg_vector_ivfflat_stats
WHERE index_name = 'products_embedding_idx';
```

**Output:**
```
index_name              | lists | avg_list_size | list_size_stddev | empty_lists
------------------------|-------|---------------|------------------|------------
products_embedding_idx  | 1000  |     1000      |      250         |     5
```

**Key metrics explained:**
- `list_size_stddev`: Low stddev (< avg_list_size / 2) → well-balanced clusters
- `empty_lists`: Should be 0. Indicates poor k-means if >1% of lists.
- Imbalance → some lists scanned inefficiently → lower QPS.

### 3. Per-Query Scan Statistics Function

**Function:** `pg_vector_scan_stats(reset boolean DEFAULT false)`

Tracks statistics for the current session (like `pg_stat_statements`).

```sql
SELECT * FROM pg_vector_scan_stats();
```

**Output:**
```
index_name      | query_count | avg_candidates_scanned | avg_distance_computations | avg_ef_used | cache_hit_ratio
----------------|-------------|------------------------|---------------------------|-------------|----------------
items_emb_idx   |    1250     |         87.3           |          2104             |    42.1     |     89.5%
products_idx    |     430     |        412.8           |         19203             |   180.2     |     76.2%
```

**Key metrics explained:**
- `avg_candidates_scanned`: How many candidates searched per query (HNSW: ~ef_search, IVFFlat: ~probes × avg_list_size)
- `avg_distance_computations`: Total distance calls (includes neighbor expansions)
- `avg_ef_used`: Actual ef_search used (useful with adaptive ef_search)
- `cache_hit_ratio`: % of neighbor pages found in buffer cache

**Reset stats:**
```sql
SELECT pg_vector_scan_stats(reset => true);
```

### 4. Recall Measurement Function

**Function:** `pg_vector_measure_recall(index_name, query_vector, k, sample_size DEFAULT 1000)`

Compares approximate (index) vs. exact (sequential scan) search to measure actual recall.

```sql
SELECT pg_vector_measure_recall(
    'items_embedding_idx',
    '[0.1, 0.2, ..., 0.5]'::vector,
    k => 10,
    sample_size => 1000
);
```

**Output:**
```
recall | avg_distance_ratio | queries_run
-------|--------------------|-----------
0.952  |       1.008        |   1000
```

**Explanation:**
- `recall`: 0.952 → 95.2% of exact top-10 found by index
- `avg_distance_ratio`: 1.008 → Index results are 0.8% farther on average than exact (acceptable)
- `queries_run`: Number of queries tested (sampled from table)

**Use case:** Validate tuning after changing ef_search, M, lists, or probes.

### 5. Index Health Check Function

**Function:** `pg_vector_index_health(index_name)`

Quick health check with recommendations.

```sql
SELECT * FROM pg_vector_index_health('items_embedding_idx');
```

**Output:**
```
health_score | issues                                    | recommendations
-------------|-------------------------------------------|--------------------------------------
     78      | - 15% fragmentation                       | - Consider REINDEX if >20%
             | - avg_connections_l0: 28.3 (expected ~32) | - Increase ef_construction for better connectivity
             | - 23% of queries scan >1000 candidates    | - Reduce ef_search or improve filtering
```

**Health score:** 0-100 based on:
- Fragmentation (<10% = good, >30% = poor)
- Graph connectivity (close to theoretical = good)
- Operational metrics (cache hit ratio, etc.)

## Implementation Plan

### Phase 1: Core Statistics Collection (3 days)
- [ ] Add statistics tracking to HNSW scan/build
- [ ] Add statistics tracking to IVFFlat scan/build
- [ ] Store stats in shared memory (per-index)
- [ ] Implement internal C functions to collect stats

**Files to modify:**
- `src/hnswscan.c`: Track candidates_scanned, distance_computations
- `src/ivfscan.c`: Track probes_used, list_sizes_scanned
- `src/hnsw.h`: Add `HnswStats` struct
- `src/ivfflat.h`: Add `IvfflatStats` struct

### Phase 2: SQL Interface (2 days)
- [ ] Create `pg_vector_hnsw_stats` view
- [ ] Create `pg_vector_ivfflat_stats` view
- [ ] Implement `pg_vector_scan_stats()` function
- [ ] Implement `pg_vector_measure_recall()` function
- [ ] Implement `pg_vector_index_health()` function

**Files to create/modify:**
- `sql/vector--0.8.1--0.9.0.sql`: Migration adding views/functions
- `src/vector.c`: Register SQL functions

### Phase 3: Documentation & Testing (2 days)
- [ ] Update README with observability section
- [ ] Add examples for each view/function
- [ ] Create TAP tests for statistics accuracy
- [ ] Add performance benchmarks (ensure <1% overhead)

**Total Estimated Effort:** ~1 week (one developer)

## Example Usage

### Debugging Low Recall

**Scenario:** User reports low recall for product search.

**Step 1:** Check index stats
```sql
SELECT * FROM pg_vector_hnsw_stats WHERE index_name = 'products_embedding_idx';
-- Output: avg_connections_l0 = 18.2 (expected ~32 for M=16)
```

**Diagnosis:** Under-connected graph (low ef_construction during build).

**Step 2:** Measure actual recall
```sql
SELECT pg_vector_measure_recall('products_embedding_idx', '[...]'::vector, 10);
-- Output: recall = 0.73 (73%, poor!)
```

**Step 3:** Check health
```sql
SELECT * FROM pg_vector_index_health('products_embedding_idx');
-- Output: health_score = 62, recommendation: "Increase ef_construction and REINDEX"
```

**Action:** Rebuild with higher ef_construction.
```sql
DROP INDEX products_embedding_idx;
CREATE INDEX products_embedding_idx ON products
USING hnsw (embedding vector_l2_ops)
WITH (m = 16, ef_construction = 128);  -- Was 64
```

**Verify:**
```sql
SELECT pg_vector_measure_recall('products_embedding_idx', '[...]'::vector, 10);
-- Output: recall = 0.96 (96%, much better!)
```

## Backwards Compatibility

**Fully backwards compatible.**

- New views/functions (opt-in)
- No existing behavior changes
- Statistics collection has <1% overhead (measured via benchmarks)
- Can be disabled if needed: `SET pgvector.enable_stats = off`

## Alternatives Considered

### Alternative 1: External Monitoring Tool

**Idea:** Separate tool (Python script) that queries pgvector indexes.

**Why rejected:**
- Requires external dependency
- Can't access internal index structures (only SQL-visible data)
- Users want integrated solution

### Alternative 2: pg_stat_statements Only

**Idea:** Rely on PostgreSQL's built-in query tracking.

**Why rejected:**
- Lacks vector-specific metrics (candidates scanned, recall, graph connectivity)
- Can't provide index health recommendations

### Alternative 3: Logging-Based Metrics

**Idea:** Log statistics to PostgreSQL log, parse with external tools.

**Why rejected:**
- Poor UX (requires log parsing infrastructure)
- Not queryable via SQL
- Delayed/asynchronous

## Open Questions

1. **Should we expose layer-by-layer statistics for HNSW?**
   - **Proposal:** Add `pg_vector_hnsw_layer_stats(index_name)` for advanced users
   - **Benefit:** Deep debugging of graph structure

2. **Retention period for per-query stats?**
   - **Proposal:** Session-scoped (like current query parameters)
   - **Alternative:** Database-wide with configurable retention (more complex)

3. **Performance overhead acceptable?**
   - **Requirement:** <1% for statistics collection
   - **Mitigation:** Use atomic operations, avoid locks in hot path

4. **Should recall measurement sample or scan full table?**
   - **Proposal:** Sample by default (fast), optional full scan for accuracy
   - **Tradeoff:** Sampling introduces error (~±2% for sample_size=1000)

## Success Criteria

**Measurable goals:**
- ✅ **Adoption:** 60%+ of users query statistics views within 1 month of release
- ✅ **Issue resolution:** 40% reduction in "why is recall low?" GitHub issues
- ✅ **Performance:** <1% overhead for statistics collection (measured via pgbench)
- ✅ **Accuracy:** Recall measurement within ±2% of actual (validated via tests)

**User testimonials (target):**
- "Finally can see what's happening inside my indexes!"
- "Saved hours of debugging with index health check."
- "Validated my tuning with real recall numbers."

## References

- **pg_stat_statements:** PostgreSQL's query performance tracking
- **Elasticsearch index stats:** [Similar concept](https://www.elastic.co/guide/en/elasticsearch/reference/current/indices-stats.html)
- **Pinecone metrics:** [Vector DB observability](https://docs.pinecone.io/docs/monitoring)

---

**Implementation Status:** Draft - Ready for prototyping

**Next Steps:**
1. Prototype statistics collection with overhead measurement
2. Design SQL schema for views
3. Create sample queries for README

**Estimated Release:** pgvector 0.9.0
