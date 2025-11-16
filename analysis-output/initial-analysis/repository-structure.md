# pgvector Repository Structure

**Analysis Commit:** `a126c02184326287f8024bfce4c43d4e2fa099aa`

## Directory Tree with Descriptions

```
pgvector/
├── .github/
│   └── workflows/
│       └── build.yml                 # CI/CD pipeline (Ubuntu, macOS, Windows, i386, Valgrind)
│
├── src/                               # Core C implementation (13,401 lines)
│   ├── vector.c                       # Main vector type implementation (1,321 lines)
│   ├── vector.h                       # Vector type definitions
│   ├── halfvec.c                      # Half-precision vector type (862 lines)
│   ├── halfvec.h                      # Half-precision type definitions
│   ├── sparsevec.c                    # Sparse vector type (822 lines)
│   ├── sparsevec.h                    # Sparse vector definitions
│   ├── bitvec.c                       # Binary vector type (608 lines)
│   ├── bitvec.h                       # Binary vector definitions
│   ├── bitutils.c                     # Bit manipulation utilities (159 lines)
│   ├── bitutils.h                     # Bit utilities header
│   ├── halfutils.c                    # Half-precision utilities (318 lines)
│   ├── halfutils.h                    # Half-precision utilities header
│   │
│   ├── hnsw.c                         # HNSW index main logic (579 lines)
│   ├── hnsw.h                         # HNSW type definitions and constants (512 lines)
│   ├── hnswbuild.c                    # HNSW index building (1,227 lines)
│   ├── hnswinsert.c                   # HNSW insert operations (334 lines)
│   ├── hnswscan.c                     # HNSW index scanning (593 lines)
│   ├── hnswutils.c                    # HNSW utilities and graph operations (1,426 lines)
│   ├── hnswvacuum.c                   # HNSW vacuum/cleanup (574 lines)
│   │
│   ├── ivfflat.c                      # IVFFlat index main logic (338 lines)
│   ├── ivfflat.h                      # IVFFlat type definitions (345 lines)
│   ├── ivfbuild.c                     # IVFFlat index building (1,053 lines)
│   ├── ivfinsert.c                    # IVFFlat insert operations (259 lines)
│   ├── ivfscan.c                      # IVFFlat index scanning (617 lines)
│   ├── ivfkmeans.c                    # K-means clustering for IVFFlat (1,004 lines)
│   ├── ivfutils.c                     # IVFFlat utilities (411 lines)
│   └── ivfvacuum.c                    # IVFFlat vacuum/cleanup (381 lines)
│
├── sql/                               # SQL extension definitions
│   ├── vector.sql                     # Main extension SQL (1,100+ lines)
│   │                                  # Defines types, operators, functions, aggregates
│   │
│   └── vector--*.sql                  # Migration scripts for version upgrades
│       ├── vector--0.1.0--0.1.1.sql  # Migration from 0.1.0 to 0.1.1
│       ├── ...                        # (35 migration files total)
│       └── vector--0.8.0--0.8.1.sql  # Latest migration
│
├── test/                              # Test suite
│   ├── sql/                           # Regression test inputs (1,068 lines total)
│   │   ├── vector_type.sql            # Tests for vector type operations
│   │   ├── hnsw_vector.sql            # Tests for HNSW with vector type
│   │   ├── hnsw_halfvec.sql           # Tests for HNSW with halfvec type
│   │   ├── hnsw_sparsevec.sql         # Tests for HNSW with sparsevec type
│   │   ├── hnsw_bit.sql               # Tests for HNSW with bit type
│   │   ├── ivfflat_vector.sql         # Tests for IVFFlat with vector type
│   │   ├── ivfflat_halfvec.sql        # Tests for IVFFlat with halfvec type
│   │   ├── ivfflat_bit.sql            # Tests for IVFFlat with bit type
│   │   ├── sparsevec.sql              # Tests for sparsevec operations
│   │   ├── halfvec.sql                # Tests for halfvec operations
│   │   ├── bit.sql                    # Tests for bit operations
│   │   ├── btree.sql                  # B-tree index tests
│   │   ├── cast.sql                   # Type casting tests
│   │   └── copy.sql                   # COPY command tests
│   │
│   ├── expected/                      # Expected test outputs (baseline)
│   │   └── *.out                      # One per SQL test file
│   │
│   ├── t/                             # TAP (Test Anything Protocol) performance tests
│   │   │                              # (3,736 lines total, 44 test files)
│   │   ├── 001_ivfflat_wal.pl         # IVFFlat WAL logging tests
│   │   ├── 002_ivfflat_vacuum.pl      # IVFFlat vacuum tests
│   │   ├── 003_ivfflat_vector_build_recall.pl  # Build recall validation
│   │   ├── 004_ivfflat_vector_insert_recall.pl # Insert recall validation
│   │   ├── 009_ivfflat_filtering.pl   # Filtering with IVFFlat
│   │   ├── 010_hnsw_wal.pl            # HNSW WAL logging tests
│   │   ├── 011_hnsw_vacuum.pl         # HNSW vacuum tests
│   │   ├── 012_hnsw_vector_build_recall.pl     # HNSW build recall
│   │   ├── 013_hnsw_vector_insert_recall.pl    # HNSW insert recall
│   │   ├── 014_hnsw_vector_vacuum_recall.pl    # HNSW vacuum recall
│   │   ├── 017_hnsw_filtering.pl      # Filtering with HNSW
│   │   └── ...                        # (44 files total)
│   │
│   └── perl/                          # Perl test utilities
│       └── PostgreSQL/                # Custom PostgreSQL test helpers
│           └── Test/                  # (for compatibility with older PG versions)
│
├── Makefile                           # Unix/Linux build configuration (85 lines)
│   │                                  # Uses PostgreSQL PGXS (extension build system)
│   │                                  # Compiler flags: -march=native, -ftree-vectorize
│   │
├── Makefile.win                       # Windows (MSVC) build configuration (94 lines)
│
├── vector.control                     # PostgreSQL extension metadata
│   │                                  # Declares extension name, version, schema
│
├── Dockerfile                         # Docker image for multi-arch builds
│   │                                  # Supports AMD64 and ARM64
│
├── README.md                          # Comprehensive documentation (1,339 lines)
│   │                                  # Installation, usage, API reference, troubleshooting
│
├── CHANGELOG.md                       # Version history (230 lines)
│   │                                  # Detailed changes since v0.1.0 (April 2021)
│
├── LICENSE                            # PostgreSQL License
│
├── META.json                          # PGXN (PostgreSQL Extension Network) metadata
│
├── .editorconfig                      # Code style settings
│
└── .gitignore                         # Git ignore patterns

```

## File Organization by Concern

### 1. Type System (Core Data Structures)

**Files:** `vector.{c,h}`, `halfvec.{c,h}`, `sparsevec.{c,h}`, `bitvec.{c,h}`, `bitutils.{c,h}`, `halfutils.{c,h}`

**Responsibility:** Define the 4 vector types and their operations.

**Key Structures:**
- `Vector` - 32-bit float vector (max 16,000 dimensions)
- `Halfvec` - 16-bit float vector (max 16,000 dimensions)
- `Sparsevec` - Sparse vector (max 1B dimensions, 16k non-zero)
- Binary vectors using PostgreSQL's native `bit` type

**Operations Provided:**
- Input/output (text and binary serialization)
- Type casting
- Element-wise arithmetic (+, -, *, ||)
- Distance functions (L2, cosine, inner product, L1, Hamming, Jaccard)
- Utility functions (normalize, binary_quantize, subvector)
- Aggregates (avg, sum)

**Design Pattern:** Each type follows the same structure:
1. Type definition with varlena header
2. Input/output functions for SQL interface
3. Operators and support functions
4. Distance computation with SIMD optimization

### 2. HNSW Index Implementation

**Files:** `hnsw.{c,h}`, `hnswbuild.c`, `hnswinsert.c`, `hnswscan.c`, `hnswutils.c`, `hnswvacuum.c`

**Total Lines:** ~4,733 (35% of codebase)

**Key Components:**

| File | Lines | Purpose |
|------|-------|---------|
| `hnsw.h` | 512 | Type definitions, constants, macros, function declarations |
| `hnsw.c` | 579 | Index AM callbacks, option parsing, validation |
| `hnswbuild.c` | 1,227 | Index construction (sequential and parallel) |
| `hnswinsert.c` | 334 | Single-tuple inserts, update handling |
| `hnswscan.c` | 593 | Index scan (search), iterative scan support |
| `hnswutils.c` | 1,426 | Core algorithm (graph search, neighbor selection) |
| `hnswvacuum.c` | 574 | Cleanup deleted tuples, rebuild neighbor links |

**Data Structures:**
```c
// Graph node
HnswElementData {
    HnswElementPtr next;                  // Linked list
    ItemPointerData heaptids[10];         // Heap tuple IDs (robustness)
    uint8 level;                          // Node level in hierarchy
    HnswNeighborsPtr neighbors;           // Adjacency lists per level
    DatumPtr value;                       // Vector data
    LWLock lock;                          // Concurrent access control
}

// Neighbor array for one level
HnswNeighborArray {
    int length;                           // Number of neighbors
    HnswCandidate items[];                // Neighbor list
}

// Search candidate (priority queue element)
HnswSearchCandidate {
    pairingheap_node c_node;              // Candidate queue node
    pairingheap_node w_node;              // Working queue node
    HnswElementPtr element;
    double distance;
}
```

**Key Algorithms:**
1. **Graph Construction** (`hnswbuild.c:157`): Inserts elements with probabilistic level assignment
2. **Search Layer** (`hnswutils.c:436`): Greedy search with backtracking
3. **Neighbor Selection** (`hnswutils.c:123`): Heuristic for maintaining small-world properties

### 3. IVFFlat Index Implementation

**Files:** `ivfflat.{c,h}`, `ivfbuild.c`, `ivfinsert.c`, `ivfscan.c`, `ivfkmeans.c`, `ivfutils.c`, `ivfvacuum.c`

**Total Lines:** ~3,408 (25% of codebase)

**Key Components:**

| File | Lines | Purpose |
|------|-------|---------|
| `ivfflat.h` | 345 | Type definitions, constants, macros |
| `ivfflat.c` | 338 | Index AM callbacks, option parsing |
| `ivfbuild.c` | 1,053 | Index build (sampling, k-means, sorting, insertion) |
| `ivfinsert.c` | 259 | Single-tuple inserts |
| `ivfscan.c` | 617 | Index scan with probing, iterative scan support |
| `ivfkmeans.c` | 1,004 | K-means clustering with triangle inequality optimization |
| `ivfutils.c` | 411 | Utilities (metadata, page management) |
| `ivfvacuum.c` | 381 | Vacuum and cleanup |

**Data Structures:**
```c
// Cluster centroid
IvfflatListData {
    BlockNumber startPage;                // First page of this list
    BlockNumber insertPage;               // Current insert target
    Vector center;                        // Centroid vector
}

// Build state (k-means)
IvfflatBuildState {
    VectorArray samples;                  // Sampled vectors for training
    VectorArray centers;                  // K-means centroids
    ListInfo *listInfo;                   // Metadata for each list
}

// Scan state
IvfflatScanOpaque {
    int probes;                           // Number of lists to search
    pairingheap *listQueue;               // Lists sorted by distance to query
    Tuplesortstate *sortstate;            // Sort results by distance
}
```

**Key Algorithms:**
1. **K-means** (`ivfkmeans.c:150`): Elkan's algorithm with triangle inequality
2. **Sampling** (`ivfbuild.c:254`): Reservoir sampling for large tables
3. **List Assignment** (`ivfbuild.c:389`): Assign vectors to nearest centroid
4. **Search** (`ivfscan.c:180`): Probe top-k lists, merge results

### 4. SQL Interface Layer

**Files:** `sql/vector.sql`, `sql/vector--*--*.sql` (migration scripts)

**Purpose:** Define the SQL API exposed to users.

**Contents of `vector.sql`:**
1. **Type Definitions:**
   - `vector(n)`, `halfvec(n)`, `sparsevec(n)` with typmod support
   - Input/output functions, binary send/receive
   - Type modifiers for dimension constraints

2. **Operators:**
   - Distance operators: `<->` (L2), `<#>` (inner product), `<=>` (cosine), `<+>` (L1), `<~>` (Hamming), `<%>` (Jaccard)
   - Arithmetic operators: `+`, `-`, `*`, `||` (concatenate)

3. **Functions:**
   - Distance functions: `l2_distance()`, `inner_product()`, `cosine_distance()`, etc.
   - Utilities: `vector_dims()`, `l2_normalize()`, `binary_quantize()`, `subvector()`
   - Aggregates: `avg()`, `sum()`

4. **Operator Classes:**
   - B-tree: `vector_ops`, `halfvec_ops`, `sparsevec_ops`, `bit_ops`
   - HNSW: `vector_l2_ops`, `vector_ip_ops`, `vector_cosine_ops`, `vector_l1_ops`, `bit_hamming_ops`, `bit_jaccard_ops`
   - IVFFlat: (same as HNSW)

5. **Index Access Methods:**
   - `hnsw` with support functions
   - `ivfflat` with support functions

**Migration Scripts:**
- 35 migration files covering version upgrades
- Each script contains minimal ALTER statements
- Example: `vector--0.7.4--0.8.0.sql` adds iterative scan support

### 5. Test Infrastructure

**Regression Tests** (`test/sql/*.sql`, 14 files):
- **Purpose:** Functional correctness, edge cases, error handling
- **Execution:** `make installcheck` via PostgreSQL's `pg_regress`
- **Coverage:** All types, all operators, all index types, edge cases (NULL, NaN, Infinity)

**Performance Tests** (`test/t/*.pl`, 44 files):
- **Purpose:** Recall validation, WAL correctness, vacuum behavior
- **Framework:** Perl TAP (Test Anything Protocol)
- **Execution:** `make prove_installcheck`
- **Key Tests:**
  - Recall tests: Ensure ANN results match exact search within tolerance
  - WAL tests: Verify crash recovery works correctly
  - Vacuum tests: Check deleted tuples are properly cleaned up
  - Filtering tests: Validate results with WHERE clauses

**CI/CD** (`.github/workflows/build.yml`):
- **PostgreSQL Versions:** 13, 14, 15, 16, 17, 18, 19
- **Platforms:** Ubuntu (x86-64, ARM64), macOS (Intel, Apple Silicon), Windows (x64), i386
- **Quality Checks:** Valgrind (memory leaks), scan-build (static analysis on macOS)
- **Flags:** All tests run with `-DUSE_ASSERT_CHECKING` and `-Werror` (warnings as errors)

### 6. Build System

**Makefile** (Unix/Linux/macOS):
```makefile
# Extension metadata
EXTENSION = vector
EXTVERSION = 0.8.1

# Object files (19 modules)
OBJS = src/bitutils.o src/bitvec.o src/halfutils.o src/halfvec.o \
       src/hnsw.o src/hnswbuild.o src/hnswinsert.o src/hnswscan.o \
       src/hnswutils.o src/hnswvacuum.o src/ivfbuild.o src/ivfflat.o \
       src/ivfinsert.o src/ivfkmeans.o src/ivfscan.o src/ivfutils.o \
       src/ivfvacuum.o src/sparsevec.o src/vector.o

# Optimization flags
OPTFLAGS = -march=native  # (disabled on Mac ARM, PowerPC)
PG_CFLAGS += $(OPTFLAGS) -ftree-vectorize -fassociative-math \
             -fno-signed-zeros -fno-trapping-math

# Include PostgreSQL's PGXS build system
include $(PGXS)
```

**Key Features:**
- **Auto-vectorization:** Enables SIMD (SSE, AVX) for distance functions
- **Platform-specific:** Adjusts flags for Mac ARM, PowerPC
- **Portability mode:** `make OPTFLAGS=""` for cross-platform binaries
- **Parallel tests:** TAP tests via `prove_installcheck` target

**Makefile.win** (Windows):
- Uses `nmake` and MSVC compiler
- Requires Visual Studio C++ tools
- No auto-vectorization flags (MSVC handles this differently)

## Code Metrics by Module

| Module | Files | Lines | % of Total | Primary Concern |
|--------|-------|-------|------------|-----------------|
| HNSW | 6 | 4,733 | 35.3% | Graph-based ANN index |
| IVFFlat | 7 | 3,408 | 25.4% | Clustering-based ANN index |
| Vector Type | 2 | 1,321 | 9.9% | Core vector type + distance functions |
| Halfvec Type | 2 | 862 | 6.4% | Half-precision vector type |
| Sparsevec Type | 2 | 822 | 6.1% | Sparse vector type |
| Bitvec Type | 2 | 608 | 4.5% | Binary vector type |
| Utilities | 4 | 1,647 | 12.3% | Half/bit utils |
| **Total** | **27** | **13,401** | **100%** | |

## Dependency Graph

```
PostgreSQL Extension API
         ↓
    vector.c (_PG_init)
         ↓
    ┌────┴────┬────────┬────────┐
    ↓         ↓        ↓        ↓
 vector.c  halfvec.c  sparsevec.c  bitvec.c
    ↓         ↓        ↓        ↓
    └────┬────┴────────┴────────┘
         ↓
  Distance Functions
         ↓
    ┌────┴────┐
    ↓         ↓
  hnsw.c   ivfflat.c
    ↓         ↓
  HNSW      IVFFlat
  build     build
  insert    insert
  scan      scan
  utils     kmeans
  vacuum    vacuum
```

**Key Dependencies:**
- All modules depend on PostgreSQL headers (`postgres.h`, `fmgr.h`, etc.)
- Index modules (`hnsw*`, `ivfflat*`) depend on type headers (`vector.h`, `halfvec.h`, etc.)
- No circular dependencies
- No external libraries beyond PostgreSQL

## Design Principles Observed

1. **Separation of Concerns:** Type system, index algorithms, and SQL interface are cleanly separated.
2. **Code Reuse:** Generic type operations via function pointers (`HnswTypeInfo`, `IvfflatTypeInfo`).
3. **PostgreSQL Conventions:** Follows PostgreSQL coding style, naming conventions, and error handling patterns.
4. **Performance Focus:** SIMD optimization, parallel builds, memory-efficient types.
5. **Robustness:** Comprehensive tests, careful error handling, graceful degradation.

## Build Artifacts

**Generated Files:**
- `sql/vector--0.8.1.sql` (copied from `sql/vector.sql` during build)
- `*.o` (object files)
- `vector.so` (Linux), `vector.dylib` (macOS), `vector.dll` (Windows)
- `vector.bc` (LLVM bitcode, for JIT compilation in PostgreSQL)

**Install Locations:**
- Extension library: `$(pkglibdir)/vector.{so,dylib,dll}`
- SQL scripts: `$(datadir)/extension/vector*.sql`
- Control file: `$(datadir)/extension/vector.control`

## Notable Absences

**What's NOT in the codebase:**
- ❌ External dependencies (no vendored libraries, no Git submodules)
- ❌ Build-time code generation (no templates, no macros beyond standard C)
- ❌ GUI or CLI tools (purely a library)
- ❌ Benchmarking harness (users rely on PostgreSQL's `EXPLAIN ANALYZE`)
- ❌ Python/shell scripts for automation (build is pure Make/nmake)

This minimalism is intentional: the project focuses on being a high-quality PostgreSQL extension, nothing more.
