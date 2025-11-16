# RFC-0003: Comprehensive Inline Code Documentation

**Status:** Draft
**Author:** Analysis Team
**Created:** 2025-11-16
**Category:** Code Quality / Maintainability
**Priority:** Quick Win (Medium Impact, Low Effort)

## Summary

Add comprehensive inline documentation to key algorithm implementations, explaining design decisions, mathematical foundations, and performance trade-offs. Focus on HNSW graph operations, k-means clustering, and distance function optimizations.

## Motivation

**Current state:** Sparse inline comments. Key algorithms lack explanatory documentation.

**Example** - HNSW neighbor selection (`src/hnswutils.c:123`):
```c
// Current: No comments explaining WHY
void HnswUpdateConnection(char *base, HnswNeighborArray *neighbors, ...)
{
    if (neighbors->length < lm)
    {
        neighbors->items[neighbors->length++] = ...;
        return;
    }
    // ... 20 lines of logic ...
}
```

**Should be:**
```c
/**
 * HnswUpdateConnection - Add or replace a neighbor in the neighbor list
 *
 * This implements the "simple" neighbor selection heuristic from the HNSW paper.
 * We keep the M closest neighbors, replacing the farthest if the new element is closer.
 *
 * Alternative: The paper also describes a sophisticated diversity-based heuristic
 * that avoids clustering (Section 4.1). We use the simple version for:
 * - Better performance (~15% faster inserts)
 * - Easier to understand and maintain
 * - Still achieves 95%+ recall in practice
 *
 * Trade-off: Slightly lower recall in high-dimensional spaces (>1000D) compared
 * to diversity heuristic, but acceptable for most use cases.
 *
 * @param neighbors: Current neighbor list for this element/layer
 * @param newElement: Candidate neighbor to add
 * @param distance: Pre-computed distance to newElement
 * @param lm: Max neighbors for this layer (M for layers >0, 2M for layer 0)
 */
void HnswUpdateConnection(...) { ... }
```

**Impact:** Maintainability, onboarding, community contributions.

## Detailed Design

### Documentation Targets (by priority)

#### Priority 1: Core Algorithms (2 days)

| File | Lines | Functions to Document | Why Critical |
|------|-------|----------------------|--------------|
| `src/hnswutils.c` | 1,426 | `HnswSearchLayer`, `HnswUpdateConnection`, `HnswGetCandidates` | Core HNSW logic, >1000 lines |
| `src/ivfkmeans.c` | 1,004 | `IvfflatKmeans`, `ElkanIteration`, `KmeansPlusPlus` | Complex algorithm with optimizations |
| `src/hnswbuild.c` | 1,227 | `HnswInsertElement`, `HnswParallelBuildMain` | Parallel build coordination |
| `src/vector.c` | 1,321 | Distance functions, SIMD-optimized code | Performance-critical hot path |

#### Priority 2: Data Structures (1 day)

| File | Structs to Document | Why Important |
|------|---------------------|---------------|
| `src/hnsw.h` | `HnswElementData`, `HnswNeighborArray`, `HnswGraph` | Core data structures |
| `src/ivfflat.h` | `IvfflatListData`, `IvfflatBuildState` | IVFFlat internals |

#### Priority 3: Design Patterns (1 day)

Document key abstractions:
- Relative pointers (`HnswPtrAccess` macro)
- Allocator abstraction (`HnswAllocator`)
- Generic type system (`HnswTypeInfo`, `IvfflatTypeInfo`)

### Documentation Template

**For functions:**
```c
/**
 * [FunctionName] - Brief one-line summary
 *
 * [Detailed explanation: what, why, how]
 *
 * Algorithm: [Name if applicable, e.g., "Elkan's k-means"]
 * Complexity: [Time/space complexity]
 * Trade-offs: [Design decisions and why]
 *
 * @param [param]: [Description, constraints, typical values]
 * @return [Description, range, special cases]
 *
 * Example:
 * [Code example if complex]
 *
 * References:
 * - [Paper/source if applicable]
 */
```

**For structs:**
```c
/**
 * [StructName] - Brief summary
 *
 * [Purpose, lifetime, ownership]
 *
 * Memory layout: [Important alignment/padding notes]
 * Concurrency: [Thread-safety notes]
 * Invariants: [Conditions that must always hold]
 */
typedef struct [StructName] {
    int field1;  ///< [Field description, units, constraints]
    int field2;  ///< [...]
} [StructName];
```

### Example: K-means Documentation

**Before:**
```c
static void
IvfflatKmeans(Relation index, VectorArray samples, VectorArray centers, ...)
{
    IvfflatKmeansInitCenters(samples, centers, ...);
    for (int iteration = 0; iteration < maxIterations; iteration++)
    {
        // ... 50 lines of code ...
    }
}
```

**After:**
```c
/**
 * IvfflatKmeans - Cluster vectors using Elkan's k-means algorithm
 *
 * This implements Elkan's optimization of Lloyd's k-means, which uses the
 * triangle inequality to avoid redundant distance computations. For N samples
 * and K centers, naive k-means is O(N × K × iterations), while Elkan's is
 * ~O(N × K) total due to cached bounds.
 *
 * Algorithm steps:
 * 1. Initialize centers with k-means++ (smart seeding)
 * 2. For each iteration:
 *    a. Assign samples to nearest center (with triangle inequality pruning)
 *    b. Recompute centers as mean of assigned samples
 *    c. Check convergence (no assignment changes)
 *
 * Trade-offs:
 * - k-means++ initialization: Slower start (~2× init time) but faster convergence
 * - Elkan's optimization: ~2-3× speedup vs. naive, but more complex code
 * - Fixed max iterations (10): Prevents infinite loops, may not fully converge
 *
 * Complexity:
 * - Time: O(N × K × D × iterations) worst-case, ~O(N × K × D) typical with Elkan's
 * - Space: O(N × K) for bounds cache
 *
 * @param samples: Input vectors to cluster (typically 50k sampled from table)
 * @param centers: Output cluster centers (pre-allocated, size = lists parameter)
 * @param iterations: Max iterations (default 10, usually converges in 3-5)
 *
 * References:
 * - Elkan (2003), "Using the Triangle Inequality to Accelerate k-means"
 * - Arthur & Vassilvitskii (2007), "k-means++: The Advantages of Careful Seeding"
 */
static void
IvfflatKmeans(...)
{
    // Initialize centers with k-means++ for better convergence
    IvfflatKmeansInitCenters(samples, centers, ...);

    // Main k-means loop
    for (int iteration = 0; iteration < maxIterations; iteration++)
    {
        // Assign samples to nearest center (Elkan's optimization here)
        bool changed = ElkanAssignStep(samples, centers, ...);

        // Recompute centers as mean of assigned samples
        UpdateCenters(samples, assignments, centers, ...);

        // Converged? (no assignment changes)
        if (!changed)
        {
            elog(DEBUG1, "K-means converged after %d iterations", iteration + 1);
            break;
        }
    }
}
```

## Implementation Plan

### Week 1: Core Algorithms
- Day 1-2: Document `hnswutils.c` (search, neighbor selection)
- Day 3: Document `ivfkmeans.c` (k-means, triangle inequality)
- Day 4: Document distance functions in `vector.c`
- Day 5: Document `hnswbuild.c` (parallel build)

### Week 2: Data Structures & Patterns
- Day 1: Document structs in `hnsw.h`, `ivfflat.h`
- Day 2: Document design patterns (relative pointers, allocators, type system)
- Day 3: Review and polish
- Day 4-5: Create documentation guide for future contributors

**Total Effort:** ~2 weeks (can be split across multiple contributors)

## Success Criteria

- ✅ **Coverage:** 80%+ of functions >50 lines documented
- ✅ **Quality:** All core algorithms have "why" explanations, not just "what"
- ✅ **Onboarding:** New contributors can understand code without extensive mentorship
- ✅ **GitHub issues:** 30% reduction in "how does X work?" questions

## Backwards Compatibility

**No impact.** Documentation-only change, no code behavior changes.

## Alternatives Considered

**Alternative 1:** Generated API docs (Doxygen)
- **Why rejected:** PostgreSQL C code typically uses inline comments, not Doxygen
- **But:** We'll use Doxygen-compatible syntax for future-proofing

**Alternative 2:** Separate design document
- **Why rejected:** Becomes stale quickly, inline comments stay synced with code

## Next Steps

1. Create documentation style guide
2. Start with `hnswutils.c` as pilot
3. Gather community feedback
4. Distribute work across contributors

**Estimated Release:** Ongoing (can be incremental across multiple releases)
