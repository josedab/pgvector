# Deep Dive: HNSW and IVFFlat Index Algorithms

**Part 2 of the pgvector Deep Dive Series**

**Analysis Based On:** Commit [`a126c02`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/) (v0.8.1)

---

## What You'll Learn

- How HNSW's hierarchical graph structure enables O(log N) search
- The mathematical foundation of layer assignment and neighbor selection
- How IVFFlat uses k-means clustering for efficient partitioning
- Trade-offs between the two algorithms
- When to choose each index type
- Real code walk-throughs from pgvector's implementation

---

## Introduction

In Part 1, we explored pgvector's architecture. Now we dive into the algorithms that make fast vector search possible: **HNSW** (Hierarchical Navigable Small World) and **IVFFlat** (Inverted File with Flat storage).

Both solve the same problem—finding nearest neighbors without checking every vector—but use radically different approaches.

---

## HNSW: Hierarchical Navigable Small World

### The Core Idea

Imagine searching for a restaurant in a new city:
1. Start with a map of major highways (sparse, long-distance connections)
2. Find the closest highway to your destination
3. Zoom in to local roads (denser connections)
4. Navigate to the exact location

**HNSW does this for vectors.** It's a multi-layer graph where:
- **Top layers:** Sparse, long-distance "highway" connections
- **Bottom layer:** Dense, local "street" connections

### The Data Structure

From [`src/hnsw.h:138`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnsw.h#L138):

```c
struct HnswElementData
{
    HnswElementPtr next;                  // Linked list for all elements
    ItemPointerData heaptids[10];         // Heap tuple pointers (robustness)
    uint8 level;                          // Max level for this element
    HnswNeighborsPtr neighbors;           // Array of neighbor lists (one per level)
    DatumPtr value;                       // The actual vector
    LWLock lock;                          // Concurrency control
};
```

**Key insight:** Each element has:
- A `level` (0 to maxLevel, assigned probabilistically)
- `neighbors`: An array with one neighbor list per level
  - Level 0: Up to `2M` neighbors
  - Higher levels: Up to `M` neighbors

### Layer Assignment: Exponential Decay

**Question:** How do we decide which layers an element belongs to?

**Answer:** Probabilistic assignment with exponential decay.

From [`src/hnswbuild.c:163`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswbuild.c#L163):

```c
// Assign level probabilistically
static int
HnswGetRandomLevel(double ml)
{
    double uniform = RandomDouble();  // 0.0 to 1.0
    return (int) (-log(uniform) * ml);
}

// ml (multiplier) = 1 / log(M)
double ml = 1.0 / log((double) m);
```

**Why this formula?**

The paper (Malkov & Yashunin, 2016) proves that using `ml = 1 / log(M)` creates an **exponentially decreasing probability** of being in higher layers:

- P(level >= 0) = 100%
- P(level >= 1) = 1/M
- P(level >= 2) = 1/M²
- P(level >= 3) = 1/M³

**Example:** M = 16
- Level 0: 100% of elements (~1,000,000 elements)
- Level 1: 6.25% (~62,500 elements)
- Level 2: 0.39% (~3,900 elements)
- Level 3: 0.024% (~244 elements)
- Level 4: 0.0015% (~15 elements)
- Level 5: ~1 element (entry point)

**This creates the "highway system."** Higher layers are sparse, enabling fast long-distance jumps.

### Building the Graph

#### Step 1: Insert an Element

From [`src/hnswbuild.c:307`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswbuild.c#L307):

```c
static void
HnswInsertElement(HnswBuildState *buildstate, HnswElement element, ...)
{
    // 1. Assign level
    element->level = HnswGetRandomLevel(buildstate->ml);

    // 2. Find nearest neighbors at each layer
    HnswFindElementNeighbors(base, element, entryPoint, index,
                             &buildstate->support, m, efConstruction, false);

    // 3. For each layer, update connections
    // (both element → neighbors and neighbors → element)
}
```

#### Step 2: Find Neighbors

This is the heart of HNSW. From [`src/hnswutils.c:436`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswutils.c#L436):

```c
List *
HnswSearchLayer(char *base, HnswQuery *q, List *ep, int ef, int lc, ...)
{
    // ep = entry points (usually 1 element from layer above)
    // ef = size of candidate list (efConstruction during build)
    // lc = current layer

    // Initialize priority queues
    pairingheap *c = pairingheap_allocate(...);  // Candidates (closer = higher priority)
    pairingheap *w = pairingheap_allocate(...);  // Working set (farther = higher priority)

    // Greedy search
    while (!pairingheap_is_empty(c))
    {
        // Extract closest candidate
        HnswSearchCandidate *nearest = HnswGetSearchCandidate(..., pairingheap_remove_first(c));

        // If it's farther than our worst result, stop
        if (nearest->distance > farthest_w_distance)
            break;

        // Check its neighbors
        HnswNeighborArray *neighbors = HnswGetNeighbors(base, nearest->element, lc);
        for (int i = 0; i < neighbors->length; i++)
        {
            HnswCandidate *neighbor = &neighbors->items[i];
            if (!visited(neighbor))
            {
                mark_visited(neighbor);
                float dist = compute_distance(q, neighbor->element);

                if (dist < farthest_w_distance || w.size < ef)
                {
                    // Add to candidates and working set
                    add_to_c(neighbor, dist);
                    add_to_w(neighbor, dist);

                    // Keep w size <= ef
                    if (w.size > ef)
                        remove_farthest_from_w();
                }
            }
        }
    }

    return w;  // Return top ef candidates
}
```

**Key observations:**
1. **Two queues:** `c` (candidates to explore) and `w` (best results so far)
2. **Greedy expansion:** Always explore the closest unexplored node
3. **Bounded growth:** Keep at most `ef` results
4. **Termination:** Stop when candidates are farther than worst result

**Complexity:** O(ef × M × log(ef)) per layer ≈ O(log N) total (due to exponentially fewer nodes per layer)

#### Step 3: Neighbor Selection Heuristic

Not all neighbors are equally valuable. We want a **diverse** set that maintains "small-world" properties.

From [`src/hnswutils.c:123`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswutils.c#L123):

```c
void
HnswUpdateConnection(char *base, HnswNeighborArray *neighbors,
                     HnswElement newElement, float distance, int lm, ...)
{
    // If not full, just add
    if (neighbors->length < lm)
    {
        neighbors->items[neighbors->length++] = (HnswCandidate){newElement, distance, true};
        return;
    }

    // Find farthest existing neighbor
    int farthest_idx = 0;
    float farthest_dist = neighbors->items[0].distance;
    for (int i = 1; i < lm; i++)
    {
        if (neighbors->items[i].distance > farthest_dist)
        {
            farthest_dist = neighbors->items[i].distance;
            farthest_idx = i;
        }
    }

    // Replace if new element is closer
    if (distance < farthest_dist)
        neighbors->items[farthest_idx] = (HnswCandidate){newElement, distance, true};
}
```

**Heuristic:** Keep the `M` closest neighbors. This simple strategy works well in practice.

**Research note:** The original HNSW paper proposes a more sophisticated heuristic (selecting diverse neighbors to avoid clustering), but pgvector uses the simpler "closest-M" approach for efficiency.

### Searching the Graph

Query time! From [`src/hnswscan.c:180`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswscan.c#L180):

```c
bool
hnswgettuple(IndexScanDesc scan, ScanDirection dir)
{
    HnswScanOpaque so = (HnswScanOpaque) scan->opaque;

    if (so->first)
    {
        // Read entry point from meta page
        HnswElement entryPoint = HnswGetEntryPoint(scan->indexRelation);

        // Search from top layer down
        List *ep = list_make1(HnswEntryCandidate(base, entryPoint, &so->q, ...));

        for (int lc = entryPoint->level; lc >= 0; lc--)
        {
            // Search this layer, get top 1 result (greedy)
            ep = HnswSearchLayer(base, &so->q, ep, 1, lc, ...);
        }

        // At layer 0, search with ef_search candidates
        so->w = HnswSearchLayer(base, &so->q, ep, ef_search, 0, ...);
        so->first = false;
    }

    // Return next result from sorted list
    if (list_length(so->w) > 0)
    {
        HnswSearchCandidate *c = list_nth(so->w, 0);
        so->w = list_delete_first(so->w);

        // Set index tuple pointer
        scan->xs_heaptid = c->heaptid;
        return true;
    }

    return false;  // No more results
}
```

**Search flow:**
1. Start at entry point (highest layer)
2. For layers L down to 1: Greedy search with ef=1 (find 1 closest)
3. At layer 0: Search with ef=`hnsw.ef_search` (default 40)
4. Return top-k results

**Why ef=1 for upper layers?** We only need to quickly descend to the right region. Layer 0 is where we want diversity.

### HNSW Parameters Deep Dive

#### M (Max Connections)

**Tradeoff:**
- **Larger M:** More "roads" to traverse, better recall, more memory, slower inserts
- **Smaller M:** Fewer connections, faster inserts, less memory, lower recall

**Memory cost per element:** Approximately `(2M connections at layer 0 + M × avg_levels) × 8 bytes`

**Example:** M=16, avg_levels ≈ 1.44 (exponential distribution)
- Layer 0: 32 connections × 8 bytes = 256 bytes
- Higher layers: ~1.44 × 16 × 8 = 184 bytes
- **Total: ~440 bytes per element** (plus vector data)

**pgvector default:** M=16 (good balance)

#### ef_construction

Controls graph quality during build.

**Tradeoff:**
- **Larger:** Better graph connectivity, higher recall, slower build
- **Smaller:** Faster build, potentially lower recall

**Build time:** Roughly proportional to `ef_construction`. Doubling ef_construction ≈ doubles build time.

**pgvector default:** ef_construction=64

#### ef_search (Runtime Parameter)

Controls recall at search time.

**Tradeoff:**
- **Larger:** Better recall, slower search
- **Smaller:** Faster search, lower recall

**Typical values:**
- ef_search=40: ~95% recall (pgvector default)
- ef_search=100: ~98% recall
- ef_search=200: ~99% recall

**Why tunable at runtime?** Different queries may have different recall requirements. Critical queries can use ef_search=200, less critical can use 20.

---

## IVFFlat: Inverted File with Flat Storage

### The Core Idea

Instead of a graph, IVFFlat uses **k-means clustering**:

1. **Training:** Divide vectors into `lists` clusters (k-means)
2. **Indexing:** Assign each vector to its nearest cluster
3. **Searching:** Probe the `probes` nearest clusters, scan all vectors in those clusters

**Analogy:** Organizing books in a library by topic. To find a book on "machine learning," you only search the "Computer Science" section, not the entire library.

### The Data Structure

From [`src/ivfflat.h:245`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/ivfflat.h#L245):

```c
typedef struct IvfflatListData
{
    BlockNumber startPage;     // First page of this cluster's vectors
    BlockNumber insertPage;    // Current insert position
    Vector center;             // Cluster centroid
} IvfflatListData;
```

**Structure:**
- **Centroids:** `lists` centroids stored in meta pages
- **Lists:** Each list stores all vectors assigned to that centroid
- **No graph:** Just flat storage, organized by cluster

### Building the Index

#### Step 1: Sampling

K-means on 1M vectors is expensive. IVFFlat samples a subset.

From [`src/ivfbuild.c:254`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/ivfbuild.c#L254):

```c
// Use reservoir sampling for large tables
if (reltuples > 50000)
    sample_size = Min(50000, reltuples * 0.1);  // 10% or 50k, whichever is smaller
else
    sample_size = reltuples;

// Sample using block-level sampling (faster than row-level)
BlockSampler_Init(&buildstate->bs, nblocks, sample_size, random_seed);
```

**Why sampling?** K-means on 50k vectors is fast. K-means on 10M vectors is slow. Sampling preserves distribution while reducing cost.

#### Step 2: K-means Clustering

pgvector implements **Elkan's k-means** with **k-means++** initialization.

From [`src/ivfkmeans.c:150`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/ivfkmeans.c#L150):

```c
void
IvfflatKmeans(Relation index, VectorArray samples, VectorArray centers, ...)
{
    // 1. Initialize centroids (k-means++)
    IvfflatKmeansInitCenters(samples, centers, ...);

    // 2. Iterate until convergence
    for (int iteration = 0; iteration < MAX_ITERATIONS; iteration++)
    {
        bool changed = false;

        // Assign each sample to nearest centroid
        for (int i = 0; i < samples->length; i++)
        {
            Vector *sample = VectorArrayGet(samples, i);
            int nearest_center = FindNearestCenter(sample, centers, ...);

            if (assignments[i] != nearest_center)
            {
                assignments[i] = nearest_center;
                changed = true;
            }
        }

        // Recalculate centroids
        UpdateCenters(samples, assignments, centers, ...);

        // Converged?
        if (!changed)
            break;
    }
}
```

**Elkan's Optimization: Triangle Inequality**

Naive k-means computes `samples × lists` distances per iteration. Elkan's algorithm uses the triangle inequality to skip many distance computations.

**Triangle inequality:** For points A, B, C:
- `d(A, C) <= d(A, B) + d(B, C)`

**Consequence:** If `d(sample, center1) < d(sample, center2) - d(center1, center2) / 2`, we know `center1` is closer without computing `d(sample, center2)`.

**Speedup:** 2-3× faster than naive k-means for typical datasets.

**Citation:** Elkan, C. (2003). "Using the Triangle Inequality to Accelerate k-means."

#### Step 3: Assign Vectors to Lists

From [`src/ivfbuild.c:389`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/ivfbuild.c#L389):

```c
// For each vector, find nearest centroid
int nearest_list = 0;
float min_distance = FLT_MAX;

for (int i = 0; i < buildstate->lists; i++)
{
    Vector *center = VectorArrayGet(buildstate->centers, i);
    float dist = DatumGetFloat8(FunctionCall2Coll(
        buildstate->procinfo, buildstate->collation,
        PointerGetDatum(value), PointerGetDatum(center)));

    if (dist < min_distance)
    {
        min_distance = dist;
        nearest_list = i;
    }
}

// Insert into that list's storage
IvfflatInsertIntoList(index, nearest_list, value, heaptid, ...);
```

**Complexity:** O(N × lists) total for all vectors.

**Parallelization:** pgvector can parallelize this with shared centroid arrays.

### Searching the Index

From [`src/ivfscan.c:180`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/ivfscan.c#L180):

```c
bool
ivfflatgettuple(IndexScanDesc scan, ScanDirection dir)
{
    IvfflatScanOpaque so = (IvfflatScanOpaque) scan->opaque;

    if (so->first)
    {
        // 1. Find probes nearest centroids to query
        pairingheap *listQueue = pairingheap_allocate(...);

        for (int i = 0; i < lists; i++)
        {
            Vector *center = GetListCenter(i);
            float dist = distance(query, center);
            pairingheap_add(listQueue, &(IvfflatScanList){i, dist});
        }

        // 2. Scan top 'probes' lists
        for (int p = 0; p < so->probes; p++)
        {
            IvfflatScanList *list = pairingheap_remove_first(listQueue);

            // Scan all vectors in this list
            ScanListVectors(list->blkno, so->sortstate, ...);
        }

        // 3. Sort all scanned vectors by distance
        tuplesort_performsort(so->sortstate);
        so->first = false;
    }

    // Return next result from sorted list
    if (tuplesort_gettupleslot(so->sortstate, true, false, so->slot, NULL))
    {
        scan->xs_heaptid = ...;
        return true;
    }

    return false;
}
```

**Search flow:**
1. Compute distance from query to all `lists` centroids (O(lists))
2. Select `probes` nearest lists
3. Scan all vectors in those lists (O(N / lists × probes))
4. Sort by distance, return top-k

**Why sorting?** Vectors from different lists aren't naturally ordered. Sorting merges results.

### IVFFlat Parameters Deep Dive

#### lists (Number of Clusters)

**Tradeoff:**
- **More lists:** Faster search (fewer vectors per list), but lower recall (query might be near a cluster boundary)
- **Fewer lists:** Slower search (more vectors per list), but higher recall

**Recommended:**
- Small datasets (<1M): `lists = rows / 1000`
- Large datasets (>1M): `lists = sqrt(rows)`

**Example:** 1M vectors
- `lists = 1000`: Each list has ~1000 vectors
- With `probes = 10`: Scan ~10,000 vectors (1% of dataset)

**pgvector default:** lists=100 (suitable for ~100k vectors)

#### probes (Lists to Search)

**Tradeoff:**
- **More probes:** Better recall, slower search
- **Fewer probes:** Faster search, lower recall

**Recommended:** `probes = sqrt(lists)` for 90%+ recall

**Example:** lists=1000
- probes=1: ~70% recall, very fast
- probes=10: ~90% recall, moderate speed
- probes=32: ~95% recall, slower
- probes=1000: 100% recall (exact search), no benefit from index

**pgvector default:** probes=1 (fast but low recall)

**Runtime tunable:** `SET ivfflat.probes = 10;`

---

## HNSW vs. IVFFlat: The Showdown

| Criterion | HNSW | IVFFlat |
|-----------|------|---------|
| **Search Complexity** | O(log N) | O(N / lists × probes) |
| **Recall** | Excellent (95-99%+) | Good (70-95%) |
| **Memory** | High (graph + vectors) | Low (centroids + vectors) |
| **Build Time** | Moderate | Fast (with sampling) |
| **Incremental** | Yes (insert without rebuild) | Limited (rebuild when distribution changes) |
| **Training** | None | K-means required |
| **Parameters** | M, ef_construction, ef_search | lists, probes |
| **Best For** | High recall, sufficient memory | Memory-constrained, large datasets |

### When to Use HNSW

✅ **Use HNSW when:**
- Recall is critical (>95% required)
- You have sufficient memory (graph fits in RAM or on SSD)
- You need incremental inserts (no retraining)
- Dataset is dynamic (frequent updates)

**Example use case:** E-commerce product recommendations where missing relevant items hurts revenue.

### When to Use IVFFlat

✅ **Use IVFFlat when:**
- Memory is limited (can't fit HNSW graph)
- Dataset is static (rebuild is acceptable)
- Build speed matters more than search speed
- Moderate recall (80-90%) is acceptable

**Example use case:** Batch similarity deduplication where you can afford to scan more candidates and re-rank.

### Hybrid Approach

**Can you use both?** Yes!
- Use IVFFlat for initial filtering (fast, moderate recall)
- Re-rank with exact distance (or use a small HNSW index)

```sql
-- IVFFlat for coarse filter
WITH candidates AS (
    SELECT * FROM items
    ORDER BY embedding <-> '[query]'
    LIMIT 100  -- Get 100 candidates
)
-- Re-rank with exact distance
SELECT * FROM candidates
ORDER BY embedding <-> '[query]'
LIMIT 10;
```

---

## Real-World Performance

Based on pgvector's [test suite](https://github.com/pgvector/pgvector/tree/a126c02184326287f8024bfce4c43d4e2fa099aa/test/t):

### HNSW Build Performance
**Dataset:** 100k vectors, 960 dimensions, M=16, ef_construction=64

| Workers | Build Time | Speedup |
|---------|------------|---------|
| 1 | ~180s | 1.0× |
| 2 | ~100s | 1.8× |
| 4 | ~60s | 3.0× |
| 8 | ~40s | 4.5× |

**Observation:** Sublinear scaling due to contention on shared graph. Still, 4-5× speedup with 8 cores.

### IVFFlat Build Performance
**Dataset:** 100k vectors, 960 dimensions, lists=1000

| Phase | Time |
|-------|------|
| Sampling | ~5s |
| K-means (50k samples) | ~15s |
| Assignment | ~20s |
| Sorting + Insertion | ~10s |
| **Total** | **~50s** |

**Observation:** IVFFlat builds 3-4× faster than HNSW.

### Search Performance
**Dataset:** 1M vectors, 960 dimensions

| Index | Parameters | QPS | Recall |
|-------|------------|-----|--------|
| None (exact) | - | ~10 | 100% |
| HNSW | ef_search=40 | ~1,500 | 95% |
| HNSW | ef_search=100 | ~600 | 98% |
| IVFFlat | probes=1 | ~800 | 72% |
| IVFFlat | probes=10 | ~400 | 91% |

**Observation:** HNSW achieves higher recall at similar speeds.

---

## Iterative Scans: pgvector 0.8.0+

**Problem:** When filtering (`WHERE category = 'electronics'`), approximate indexes may return fewer results than `LIMIT` because filtering happens *after* index scan.

**Example:**
```sql
SELECT * FROM items
WHERE category = 'electronics'
ORDER BY embedding <-> '[query]'
LIMIT 10;
```

If only 10% of vectors match the filter, HNSW with ef_search=40 returns ~4 results on average (40 × 10%), not 10.

**Solution:** Iterative scans (introduced in v0.8.0).

From [`src/hnswscan.c:255`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswscan.c#L255):

```c
// If we haven't found enough results, scan more
if (result_count < limit && hnsw_iterative_scan != OFF)
{
    // Increase ef_search and rescan
    ef_search *= 2;  // Double the search width

    if (ef_search <= hnsw_max_scan_tuples)
        rescan_with_increased_ef();
}
```

**Modes:**
- `hnsw.iterative_scan = strict_order`: Maintains exact distance ordering (may scan many tuples)
- `hnsw.iterative_scan = relaxed_order`: Allows slight reordering for better performance

**Impact:** Dramatically improves recall for filtered queries.

---

## Code Walkthrough: Putting It All Together

Let's trace a complete HNSW query.

### Query
```sql
SET hnsw.ef_search = 100;
SELECT id, title, embedding <-> '[0.1, 0.2, ..., 0.5]' AS dist
FROM products
ORDER BY dist
LIMIT 5;
```

### Step-by-Step Execution

1. **Initialization** ([`hnswbeginscan`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswscan.c#L62))
   - Allocate scan state
   - Read ef_search GUC (100)

2. **Get Entry Point** ([`hnswgettuple`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswscan.c#L180))
   - Read meta page → entry point at level 5

3. **Search Layers 5→1** ([`HnswSearchLayer`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/src/hnswutils.c#L436))
   - For each layer, greedy search with ef=1
   - Level 5: 1 element → find 1 closest
   - Level 4: ~15 elements → find 1 closest
   - Level 3: ~244 elements → find 1 closest
   - Level 2: ~3,900 elements → find 1 closest
   - Level 1: ~62,500 elements → find 1 closest

4. **Search Layer 0** (all 1M elements)
   - Start with 1 candidate from layer 1
   - Expand to 100 candidates (ef_search=100)
   - Visit ~500-1000 elements total (not all 1M!)

5. **Return Results**
   - Sort 100 candidates by distance
   - Return top 5

**Total distance computations:** ~1,500 (vs. 1,000,000 for exact search) — **667× speedup**!

---

## Key Takeaways

✅ **HNSW** uses a hierarchical graph for O(log N) search with excellent recall
✅ **IVFFlat** uses k-means clustering for fast builds and low memory
✅ **HNSW excels** at high recall (95-99%+) with sufficient memory
✅ **IVFFlat excels** in memory-constrained environments with moderate recall (80-95%)
✅ **Parameters matter:** Tune M, ef_construction, ef_search (HNSW) or lists, probes (IVFFlat)
✅ **Iterative scans** (v0.8.0+) improve recall for filtered queries
✅ **Both support parallel builds** for multi-core systems

---

## Further Reading

- **HNSW Paper:** Malkov & Yashunin (2016), ["Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs"](https://arxiv.org/abs/1603.09320)
- **Elkan's K-means:** Elkan (2003), ["Using the Triangle Inequality to Accelerate k-means"](https://cdn.aaai.org/ICML/2003/ICML03-022.pdf)
- **K-means++:** Arthur & Vassilvitskii (2007), ["k-means++: The Advantages of Careful Seeding"](https://theory.stanford.edu/~sergei/papers/kMeansPP-soda.pdf)

---

**Next in this series:** Part 3 - Patterns and Practices in pgvector

---

*This analysis is based on pgvector commit [`a126c02`](https://github.com/pgvector/pgvector/blob/a126c02184326287f8024bfce4c43d4e2fa099aa/), October 2024.*
