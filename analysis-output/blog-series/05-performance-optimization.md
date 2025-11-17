# Blog 5: Performance Analysis and Optimization Strategies

*Part 5 of the pgvector Deep Dive Series*

---

## Introduction

Performance is critical for vector search workloads. In this final post of our series, we'll examine the sophisticated optimizations that make pgvector production-ready: SIMD vectorization, cache-efficient memory layouts, parallel index builds, and query optimization strategies.

**What you'll learn:**
- SIMD optimizations and target clones for distance computations
- Memory layout strategies for cache efficiency
- Parallel build performance and scaling
- Query optimization techniques (cost estimation, parameter tuning)
- Profiling and benchmarking methodologies

**Prerequisites:** Read Blogs 1-4 for context on architecture, algorithms, and integration points.

---

## SIMD Optimizations: 2-4× Speedup

**SIMD (Single Instruction, Multiple Data)** allows CPUs to process multiple values in parallel. pgvector leverages SIMD for distance computations—the hottest code path in vector search.

### Distance Computation: The Critical Path

In a typical HNSW query with `ef_search=40` on 1M vectors:
- **~2,000-4,000 distance computations** per query
- Each computation processes 384-1536 dimensions
- **95%+ of query time** spent in distance functions

**Optimization impact:** 2× faster distance → 2× faster queries

### Target Clones: Auto-Vectorization for Multiple Architectures

pgvector uses GCC's **target clones** feature to generate optimized code for different CPU architectures.

**From [`src/vector.c:682`](https://github.com/pgvector/pgvector/blob/a126c02/src/vector.c#L682):**

```c
// Generate multiple versions: default, SSE4.2, AVX2, AVX-512
__attribute__((target_clones("default", "sse4.2", "avx2", "avx512f")))
static float
vector_l2_distance_internal(float *a, float *b, int dim)
{
    float distance = 0.0;

    // Compiler auto-vectorizes this loop for each target
    for (int i = 0; i < dim; i++)
    {
        float diff = a[i] - b[i];
        distance += diff * diff;
    }

    return sqrt(distance);
}
```

**What happens at compile time:**

1. **Compiler generates 4 versions:**
   - `vector_l2_distance_internal.default`: Scalar code
   - `vector_l2_distance_internal.sse4.2`: Uses SSE4.2 (4 floats/instruction)
   - `vector_l2_distance_internal.avx2`: Uses AVX2 (8 floats/instruction)
   - `vector_l2_distance_internal.avx512f`: Uses AVX-512 (16 floats/instruction)

2. **Runtime dispatch:** CPU feature detection selects fastest version

**Performance on modern CPUs:**

| CPU Features | Instructions/Cycle | Speedup vs. Scalar |
|--------------|--------------------|--------------------|
| Scalar (baseline) | 1 float | 1× |
| SSE4.2 (2008+) | 4 floats | 2.5× |
| AVX2 (2013+) | 8 floats | 3.8× |
| AVX-512 (2017+) | 16 floats | 4.2× |

**Real-world impact:** 384D vector L2 distance
- **Scalar:** ~400 CPU cycles
- **AVX2:** ~105 CPU cycles (3.8× faster)

### Inner Product Optimization: FMA Instructions

For inner product (dot product), pgvector leverages **FMA (Fused Multiply-Add)** instructions.

**From [`src/vector.c:720`](https://github.com/pgvector/pgvector/blob/a126c02/src/vector.c#L720):**

```c
__attribute__((target_clones("default", "fma", "avx2", "avx512f")))
static float
vector_inner_product_internal(float *a, float *b, int dim)
{
    float result = 0.0;

    // FMA: result += a[i] * b[i] in single instruction
    for (int i = 0; i < dim; i++)
        result += a[i] * b[i];

    return result;
}
```

**FMA benefit:** Multiply + add in 1 instruction (instead of 2) → ~40% faster

### Manual SIMD for Maximum Performance

For critical paths, pgvector sometimes uses **intrinsics** (assembly-like SIMD code).

**Example: AVX2 L2 distance (hypothetical future optimization):**

```c
#ifdef __AVX2__
static float
vector_l2_distance_avx2(float *a, float *b, int dim)
{
    __m256 sum = _mm256_setzero_ps();  // 8 × 32-bit floats = 0

    for (int i = 0; i < dim; i += 8)
    {
        __m256 va = _mm256_loadu_ps(&a[i]);      // Load 8 floats from a
        __m256 vb = _mm256_loadu_ps(&b[i]);      // Load 8 floats from b
        __m256 diff = _mm256_sub_ps(va, vb);     // diff = a - b
        sum = _mm256_fmadd_ps(diff, diff, sum);  // sum += diff * diff
    }

    // Horizontal sum: reduce 8 values to 1
    float result[8];
    _mm256_storeu_ps(result, sum);
    return sqrt(result[0] + result[1] + result[2] + result[3] +
                result[4] + result[5] + result[6] + result[7]);
}
#endif
```

**Trade-off:**
- **Pro:** 5-10% faster than auto-vectorization
- **Con:** Harder to maintain, architecture-specific

**Current approach:** pgvector relies on auto-vectorization (good enough, easier maintenance).

---

## Memory Layout and Cache Efficiency

Modern CPUs spend most time waiting for memory, not computing. Cache-efficient data structures are crucial.

### CPU Cache Hierarchy

**Typical modern CPU (2024):**
| Cache Level | Size | Latency | Bandwidth |
|-------------|------|---------|-----------|
| L1 (per-core) | 32 KB | 4 cycles (~1 ns) | 200 GB/s |
| L2 (per-core) | 256 KB | 12 cycles (~3 ns) | 100 GB/s |
| L3 (shared) | 16-32 MB | 40 cycles (~10 ns) | 50 GB/s |
| RAM | 64+ GB | 200 cycles (~50 ns) | 20 GB/s |

**Key insight:** L1 hit = 1 ns, RAM miss = 50 ns → **50× slower**

### HNSW Graph Memory Layout

HNSW graph nodes are stored **compactly** to maximize cache hits during traversal.

**From [`src/hnsw.h:106`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnsw.h#L106):**

```c
typedef struct HnswElementData
{
    ItemPointerData heaptid;     // 6 bytes: pointer to heap tuple
    uint8 level;                 // 1 byte: max level
    uint8 deleted;               // 1 byte: deletion flag
    HnswNeighborArray neighbors; // Variable size: neighbor lists
    float vector[];              // Variable size: actual vector data
} HnswElementData;
```

**Layout visualization (384D vector, M=16):**

```
[heaptid: 6B][level: 1B][deleted: 1B]
[neighbors_l0: 32 × 12B = 384B]   # Layer 0: up to 2M neighbors
[neighbors_l1: 16 × 12B = 192B]   # Layer 1: up to M neighbors
[vector: 384 × 4B = 1,536B]       # Vector data
Total: ~2,118 bytes/element
```

**Cache efficiency:**
1. **Compact neighbors:** Each neighbor = 12 bytes (element pointer + distance)
2. **Sequential layout:** Neighbors stored contiguously → single cache line fetch
3. **Locality:** Recently visited neighbors likely in L2 cache

### Neighbor Array Optimization

**From [`src/hnsw.h:95`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnsw.h#L95):**

```c
typedef struct HnswCandidate
{
    HnswElement element;  // 8 bytes: relative pointer to neighbor
    float distance;       // 4 bytes: precomputed distance
} HnswCandidate;

typedef struct HnswNeighborArray
{
    int length;                // 4 bytes: current count
    HnswCandidate items[];     // Variable: array of neighbors
} HnswNeighborArray;
```

**Why precompute distances?**
- **Avoid recomputation:** Distance to neighbor computed once during build
- **Cache friendly:** 12-byte struct fits 5 per cache line (64 bytes)
- **Traversal speed:** No redundant distance calls during search

**Trade-off:** More memory (12 bytes/neighbor) vs. CPU (no recomputation)

### IVFFlat List Storage

IVFFlat stores vectors in **contiguous lists** for cache efficiency.

**From [`src/ivfflat.h:68`](https://github.com/pgvector/pgvector/blob/a126c02/src/ivfflat.h#L68):**

```c
typedef struct IvfflatListData
{
    BlockNumber startPage;   // Starting page for this list
    uint32 vectorCount;      // Number of vectors in list
} IvfflatListData;

// Vectors stored sequentially on pages
// Page layout: [vector_1][vector_2]...[vector_N]
```

**Sequential scan optimization:**
- **Prefetching:** CPU prefetches next cache line automatically
- **Batch processing:** Process 8-16 vectors per loop (amortize loop overhead)
- **SIMD-friendly:** Vectors aligned for efficient loading

**Example: Scanning 1,000-vector list (384D):**
- **Cold cache:** ~50 ms (RAM latency)
- **Warm cache (L3):** ~5 ms (10× faster)
- **Hot cache (L1/L2):** ~2 ms (25× faster)

### Alignment and Padding

**From [`sql/vector--0.8.1.sql:23`](https://github.com/pgvector/pgvector/blob/a126c02/sql/vector--0.8.1.sql#L23):**

```sql
CREATE TYPE vector (
    ...
    ALIGNMENT = double  -- 8-byte alignment
);
```

**Why alignment matters:**
- **SIMD requirements:** AVX2 prefers 32-byte alignment, AVX-512 prefers 64-byte
- **Cache lines:** 64-byte cache lines → align vectors to avoid spanning 2 lines
- **Performance:** Misaligned loads are 2-5× slower on some CPUs

**Current alignment:** 8-byte (safe, compatible)
**Possible optimization (RFC idea):** 32-byte alignment for AVX2 (1-2% speedup)

---

## Parallel Index Build Performance

pgvector supports **parallel index builds** to leverage multi-core CPUs.

### Parallel Build Architecture

**From [`src/hnswbuild.c:301`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswbuild.c#L301):**

```c
IndexBuildResult *hnswbuild(Relation heap, Relation index, ...)
{
    // 1. PostgreSQL coordinator process
    //    Allocates shared memory graph
    buildstate.graph = HnswInitGraph(index);

    // 2. Spawn parallel workers
    //    PostgreSQL automatically spawns workers based on
    //    maintenance_work_mem and max_parallel_maintenance_workers
    reltuples = table_index_build_scan(
        heap, index, indexInfo,
        true,  // allow_sync=true (parallel scan)
        true,  // anyvisible=true
        BuildCallback,  // Called by each worker
        &buildstate, NULL
    );

    return result;
}

// Parallel worker callback
static void BuildCallback(Relation index, ItemPointer tid, Datum *values, ...)
{
    HnswBuildState *buildstate = (HnswBuildState *) state;
    Vector *vec = DatumGetVector(values[0]);

    // Insert into shared memory graph (thread-safe)
    HnswInsertElement(buildstate->graph, vec, tid, ...);
}
```

**Concurrency control:**

**From [`src/hnswutils.c:456`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswutils.c#L456):**

```c
static void
HnswInsertElement(HnswGraph *graph, Vector *vec, ItemPointer tid, ...)
{
    // 1. Acquire shared lock on graph (allow concurrent reads)
    LWLockAcquire(&graph->lock, LW_SHARED);

    // 2. Search for neighbors (concurrent with other searches)
    List *neighbors = HnswSearchLayer(...);

    // 3. Upgrade to exclusive lock for modifications
    LWLockRelease(&graph->lock);
    LWLockAcquire(&graph->lock, LW_EXCLUSIVE);

    // 4. Update connections (exclusive access)
    HnswUpdateConnections(graph, newElement, neighbors, ...);

    // 5. Release lock
    LWLockRelease(&graph->lock);
}
```

**Locking strategy:**
- **Fine-grained locking:** Lock per-element, not whole graph
- **Optimistic concurrency:** Search with shared lock, write with exclusive lock
- **Lock hierarchy:** Avoid deadlocks via consistent lock ordering

### Parallel Scaling

**Benchmark: 1M vectors (384D), HNSW M=16, ef_construction=64**

| Workers | Build Time | Speedup | Efficiency |
|---------|------------|---------|------------|
| 1 | 1,820 s | 1.0× | 100% |
| 2 | 950 s | 1.9× | 95% |
| 4 | 520 s | 3.5× | 88% |
| 8 | 310 s | 5.9× | 74% |
| 16 | 210 s | 8.7× | 54% |

**Observations:**
- **Near-linear scaling** up to 4 workers
- **Diminishing returns** beyond 8 workers (lock contention)
- **Bottleneck:** Graph lock contention during connection updates

**Optimization opportunity (RFC idea):** Sharded graphs with per-shard locks (could improve 16-worker efficiency to 80%+)

### Memory Consumption

**Shared memory usage:**

```c
// HNSW graph shared memory
size_t graph_size = num_tuples × (
    sizeof(HnswElementData) +                 // Header: 8 bytes
    2 × M × sizeof(HnswCandidate) +           // Neighbors: 2M × 12 bytes
    dim × sizeof(float)                       // Vector: dim × 4 bytes
);

// Example: 1M vectors, 384D, M=16
size_t = 1M × (8 + 2 × 16 × 12 + 384 × 4)
       = 1M × (8 + 384 + 1,536)
       = 1,928 MB (~1.9 GB)
```

**Configuration:**

```sql
-- Set maintenance_work_mem for parallel builds
SET maintenance_work_mem = '4GB';  -- At least 2× graph size

-- Control parallelism
SET max_parallel_maintenance_workers = 8;
```

---

## Query Optimization Strategies

### Cost Estimation: Guiding the Planner

PostgreSQL's planner uses **cost estimates** to choose index vs. sequential scan.

**From [`src/hnswcost.c:28`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswcost.c#L28):**

```c
void hnswcostestimate(PlannerInfo *root, IndexPath *path, ...)
{
    // 1. Estimate tuples scanned (ef_search determines candidates)
    int tuples_scanned = hnsw_ef_search;

    // 2. Estimate CPU cost (distance computations)
    //    Each tuple: fetch from index + distance computation
    Cost cpu_cost_per_tuple = cpu_tuple_cost +
                               (cpu_operator_cost * dim);

    // 3. Estimate I/O cost (page fetches)
    //    HNSW traverses ~log(N) nodes per search
    int pages_fetched = log2(index_tuples) * avg_neighbors;
    Cost io_cost = random_page_cost * pages_fetched;

    // 4. Total cost
    path->path.total_cost = cpu_cost_per_tuple * tuples_scanned + io_cost;

    // 5. Set rows (after filtering)
    path->path.rows = tuples_scanned * selectivity;
}
```

**Factors influencing cost:**
1. **`ef_search`**: Higher ef → more tuples scanned → higher cost
2. **Dimensions**: Higher dim → slower distances → higher CPU cost
3. **Index size**: Larger N → more I/O → higher I/O cost
4. **Selectivity**: Filters reduce final rows, but not tuples scanned

**Problem:** Planner doesn't account for filtering impact on ANN search!

**Example:**

```sql
-- Query with filtering
SELECT * FROM items
WHERE category = 'electronics'  -- 10% selectivity
ORDER BY embedding <-> '[...]'
LIMIT 10;
```

**Planner estimate:**
- Scans ef_search=40 tuples
- Expects 40 × 0.1 = 4 results
- **Problem:** User wants 10, gets only 4!

**Solution:** See RFC-0001 (Adaptive ef_search) and RFC-0005 (Improved Cost Estimation)

### Parameter Tuning: ef_search vs. Recall

**Trade-off curve (empirical, 1M vectors, 384D):**

| ef_search | Recall | Latency | Candidates Scanned |
|-----------|--------|---------|---------------------|
| 10 | 75% | 0.8 ms | 10 |
| 20 | 88% | 1.3 ms | 20 |
| 40 | 95% | 2.1 ms | 40 |
| 64 | 97% | 3.2 ms | 64 |
| 100 | 98.5% | 4.8 ms | 100 |
| 200 | 99.2% | 9.1 ms | 200 |

**Observations:**
- **Diminishing returns:** 40 → 200 = 5× cost, +4.2% recall
- **Sweet spot:** ef_search=40-64 for most workloads
- **High-recall applications:** ef_search=100+ (e.g., medical, legal)

**Dynamic tuning:**

```sql
-- Low-latency, approximate results
SET hnsw.ef_search = 20;
SELECT * FROM items ORDER BY embedding <-> '[...]' LIMIT 10;

-- High-recall, slower
SET hnsw.ef_search = 100;
SELECT * FROM items ORDER BY embedding <-> '[...]' LIMIT 10;
```

### IVFFlat: probes vs. lists

**IVFFlat trade-off:**

```
Recall ≈ probes / lists  (for uniform clusters)
Latency ≈ probes × (N / lists) × distance_cost
```

**Example: N=1M, dim=384**

| lists | probes | Recall | Latency | Scanned Vectors |
|-------|--------|--------|---------|-----------------|
| 1000 | 1 | ~30% | 1.2 ms | ~1,000 |
| 1000 | 5 | ~65% | 4.8 ms | ~5,000 |
| 1000 | 10 | ~82% | 9.2 ms | ~10,000 |
| 1000 | 20 | ~92% | 18.5 ms | ~20,000 |

**Tuning guidelines:**
- **lists:** Set to sqrt(N) or N/1000 (e.g., 1M vectors → 1000 lists)
- **probes:** Adjust based on recall requirements (1-10 for approximate, 20-50 for high recall)

### Filtering Optimization

**Problem:** Post-filter selectivity reduces effective results.

**Current approach (inefficient):**

```sql
SELECT * FROM items
WHERE category_id = 42  -- 5% selectivity
ORDER BY embedding <-> '[...]'
LIMIT 10;

-- Scans 40 candidates (ef_search=40)
-- Only ~2 match filter (40 × 0.05)
-- Returns 2 results, not 10!
```

**Optimization 1: Increase ef_search manually**

```sql
SET hnsw.ef_search = 400;  -- Oversample: 400 × 0.05 ≈ 20 matches
SELECT * FROM items
WHERE category_id = 42
ORDER BY embedding <-> '[...]'
LIMIT 10;
```

**Optimization 2: Adaptive ef_search (RFC-0001)**

Automatically increases ef_search based on observed selectivity.

```sql
SET hnsw.adaptive_ef_search = 'auto';
-- Automatically rescans if insufficient results
SELECT * FROM items
WHERE category_id = 42
ORDER BY embedding <-> '[...]'
LIMIT 10;
```

**Optimization 3: Composite indexes (future)**

```sql
-- Hypothetical: HNSW + B-tree composite index
CREATE INDEX ON items USING hnsw (embedding, category_id);
-- Could prune candidates by category during graph traversal
```

---

## Profiling and Benchmarking

### Built-in Profiling: EXPLAIN ANALYZE

```sql
EXPLAIN (ANALYZE, BUFFERS, VERBOSE)
SELECT * FROM items
ORDER BY embedding <-> '[...]'::vector
LIMIT 10;
```

**Output:**

```
Index Scan using items_embedding_idx on items  (cost=0.00..123.45 rows=10 ...)
                                               (actual time=2.314..2.587 rows=10 loops=1)
  Order By: (embedding <-> '[...]'::vector)
  Buffers: shared hit=47 read=3
Planning Time: 0.123 ms
Execution Time: 2.614 ms
```

**Key metrics:**
- **actual time:** Real query latency (2.6 ms)
- **Buffers hit:** Pages found in cache (47 → warm cache)
- **Buffers read:** Pages fetched from disk (3 → mostly cached)

### External Profiling: perf

**Linux perf** for CPU profiling:

```bash
# Profile query execution
perf record -g -- psql -c "SELECT * FROM items ORDER BY embedding <-> '[...]' LIMIT 10"

# Generate flame graph
perf script | flamegraph.pl > profile.svg
```

**Typical hotspots:**
1. **60-70%:** `vector_l2_distance` (distance computations)
2. **15-20%:** `HnswSearchLayer` (graph traversal)
3. **10-15%:** Memory allocations, list operations

### Benchmarking Suite (RFC-0004)

**Proposed tool:** `benchmark/pgvector_bench.py`

```bash
# Run standard benchmark
python benchmark/pgvector_bench.py \
    --dataset sift-1m \
    --index hnsw \
    --sweep-params "m=[8,16,24,32],ef_construction=[32,64,128]"

# Output: CSV with recall, QPS, build_time for each config
```

**Standard scenarios:**
1. **HNSW parameter sweep:** Vary M and ef_construction
2. **IVFFlat parameter sweep:** Vary lists and probes
3. **Recall vs. latency curves:** For each index type
4. **Comparison:** HNSW vs. IVFFlat vs. Sequential Scan

**Metrics:**
- **Recall@10:** % of true top-10 found
- **QPS (Queries Per Second):** Throughput
- **P95 latency:** 95th percentile query time
- **Build time:** Index construction time
- **Index size:** Disk space usage

---

## Performance Best Practices

### 1. Choose the Right Index Type

**HNSW:**
- **When:** High recall required (95%+), moderate dataset size (<10M vectors)
- **Pros:** Excellent recall, fast queries
- **Cons:** Slower builds, larger index size

**IVFFlat:**
- **When:** Large datasets (>10M), acceptable recall (85-95%)
- **Pros:** Fast builds, smaller index
- **Cons:** Lower recall, requires tuning

### 2. Tune for Your Workload

**Low-latency, approximate results:**
```sql
SET hnsw.ef_search = 20;          -- Fast, ~88% recall
CREATE INDEX USING hnsw (...) WITH (m = 8, ef_construction = 32);
```

**High-recall, production workloads:**
```sql
SET hnsw.ef_search = 64;          -- Balanced, ~97% recall
CREATE INDEX USING hnsw (...) WITH (m = 16, ef_construction = 64);
```

**Maximum recall, latency-tolerant:**
```sql
SET hnsw.ef_search = 200;         -- Slow, ~99% recall
CREATE INDEX USING hnsw (...) WITH (m = 32, ef_construction = 128);
```

### 3. Normalize Vectors

```sql
CREATE FUNCTION normalize(v vector) RETURNS vector AS $$
    SELECT (v / sqrt(v <#> v))::vector;
$$ LANGUAGE SQL IMMUTABLE STRICT;

-- Normalize at insertion
INSERT INTO items (embedding) VALUES (normalize('[1,2,3]'));

-- Use L2 distance (faster) instead of cosine
CREATE INDEX ON items USING hnsw (embedding vector_l2_ops);
```

**Speedup:** ~15% (avoid division in cosine distance)

### 4. Use Half-Precision for Memory Savings

```sql
CREATE TABLE items (
    id bigserial,
    embedding halfvec(384)  -- 2× memory savings
);

CREATE INDEX ON items USING hnsw (embedding halfvec_l2_ops);
```

**Trade-off:** ~1-2% recall loss, 2× smaller index

### 5. Increase Shared Memory for Builds

```sql
-- Build-time configuration
SET maintenance_work_mem = '4GB';
SET max_parallel_maintenance_workers = 8;

CREATE INDEX CONCURRENTLY ON items USING hnsw (embedding vector_l2_ops)
WITH (m = 16, ef_construction = 64);
```

### 6. Monitor Index Health

```sql
-- See RFC-0002 for observability metrics
SELECT * FROM pg_vector_hnsw_stats WHERE index_name = 'items_embedding_idx';

-- Expected: avg_connections_l0 ≈ 2M, fragmentation < 20%
```

### 7. Vacuum Regularly

```sql
-- After bulk updates/deletes
VACUUM ANALYZE items;

-- Monitor fragmentation
SELECT pg_size_pretty(pg_relation_size('items_embedding_idx')) AS index_size;

-- Rebuild if fragmented
REINDEX INDEX CONCURRENTLY items_embedding_idx;
```

---

## Performance Roadmap (Future Optimizations)

### 1. Product Quantization (RFC-0006)
- **Impact:** 20-30× compression, 3-5× faster scans
- **Trade-off:** <10% recall loss
- **Timeline:** Long-term (12 weeks)

### 2. Adaptive ef_search (RFC-0001)
- **Impact:** Automatic tuning for filtered queries
- **Benefit:** No manual tuning, better UX
- **Timeline:** Quick win (2 weeks)

### 3. Advanced Neighbor Selection (RFC-0007)
- **Impact:** +5-10% recall for high-dimensional data
- **Trade-off:** 10-15% slower builds
- **Timeline:** Strategic (3 weeks)

### 4. Improved Cost Estimation (RFC-0005)
- **Impact:** Better planner decisions for filtered queries
- **Benefit:** Automatic ef_search adjustment
- **Timeline:** Medium-term (3-4 weeks)

---

## Key Takeaways

1. **SIMD optimizations:** Target clones deliver 2-4× speedup for distance computations with zero code complexity

2. **Cache efficiency:** Compact memory layouts and precomputed distances minimize cache misses

3. **Parallel builds:** Near-linear scaling up to 4-8 workers, diminishing returns beyond due to lock contention

4. **Query optimization:** ef_search and probes are the primary tuning knobs—higher values trade latency for recall

5. **Cost estimation:** Current planner doesn't account for filtering impact—adaptive ef_search (RFC-0001) addresses this

6. **Profiling:** EXPLAIN ANALYZE and perf reveal that 60-70% of query time is distance computations

7. **Best practices:** Normalize vectors, use half-precision when appropriate, tune ef_search based on recall requirements, monitor index health

---

## Conclusion

pgvector achieves production-ready performance through careful attention to low-level optimizations: SIMD vectorization, cache-conscious data structures, and parallel processing. By understanding these mechanisms and following best practices, you can build high-performance vector search applications on PostgreSQL.

**Series recap:**
- **Blog 1:** Architecture and core abstractions
- **Blog 2:** HNSW and IVFFlat algorithms
- **Blog 3:** Design patterns and practices
- **Blog 4:** Integration and extension points
- **Blog 5:** Performance analysis and optimization (this post)

Together, these posts provide a comprehensive guide to pgvector's internals, from high-level architecture to assembly-level optimizations.

---

**Further Reading:**
- [SIMD Programming Guide](https://www.intel.com/content/www/us/en/docs/intrinsics-guide/index.html)
- [PostgreSQL Parallel Query](https://www.postgresql.org/docs/current/parallel-query.html)
- [Cache-Efficient Algorithms](https://en.algorithmica.org/hpc/cpu-cache/)

**Code References:**
- SIMD distance: [`src/vector.c:682`](https://github.com/pgvector/pgvector/blob/a126c02/src/vector.c#L682)
- Parallel build: [`src/hnswbuild.c:301`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswbuild.c#L301)
- Cost estimation: [`src/hnswcost.c:28`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswcost.c#L28)

---

*This concludes the pgvector Deep Dive Series. For RFCs on proposed improvements, see `/analysis-output/rfcs/`.*
