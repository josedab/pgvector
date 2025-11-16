# pgvector Improvement RFC Prioritization Matrix

**Analysis Date:** 2025-11-16
**Based On Commit:** `a126c02184326287f8024bfce4c43d4e2fa099aa`

## Prioritization Methodology

RFCs are evaluated on two dimensions:
- **Impact:** User value, performance gain, or quality improvement (High / Medium / Low)
- **Effort:** Development time in person-weeks (Low: <1 week, Medium: 1-4 weeks, High: >1 month)

## Impact vs. Effort Grid

```
High Impact │
           │  RFC-0002        RFC-0001
           │  (Observ)        (Adaptive)
           │
           │  RFC-0005
           │  (Pg Hints)
           │
Medium     │  RFC-0003        RFC-0007
Impact     │  (Inline Docs)   (Neighbor++)
           │
           │                  RFC-0006
           │  RFC-0004        (Compression)
Low        │  (Benchmarks)
Impact     │
           └──────────────────────────────
              Low    Medium    High
                    Effort
```

## All RFCs Overview

| RFC | Title | Impact | Effort | Category | Priority |
|-----|-------|--------|--------|----------|----------|
| RFC-0001 | Adaptive ef_search Auto-Tuning | High | Medium | Performance | **Quick Win** |
| RFC-0002 | Built-in Observability & Metrics | High | Low | Observability | **Quick Win** |
| RFC-0003 | Inline Code Documentation | Medium | Low | Quality | **Quick Win** |
| RFC-0004 | Integrated Benchmarking Suite | Low | Low | Quality | Quick Win |
| RFC-0005 | Query Optimizer Hints & Cost Model | High | Medium | Performance | Strategic |
| RFC-0006 | Vector-Specific Compression | Medium | High | Performance | Long-term |
| RFC-0007 | Advanced HNSW Neighbor Selection | Medium | Medium | Performance | Strategic |

## Quick Wins (<1 week, immediate value)

### RFC-0002: Built-in Observability & Metrics
**Impact:** High - Dramatically improves operational visibility
**Effort:** Low (~3-5 days)
**Why:** Users currently have no insight into index quality (recall, graph connectivity). Adding simple statistics views would enable better tuning and troubleshooting.

**Estimated ROI:** 10× (low effort, high user value)

### RFC-0003: Inline Code Documentation
**Impact:** Medium - Improves maintainability and onboarding
**Effort:** Low (~3-5 days for critical files)
**Why:** Key algorithms (HNSW search, k-means) lack explanatory comments. Documenting why choices were made aids future development.

**Estimated ROI:** 5× (long-term maintainability gain)

### RFC-0001: Adaptive ef_search Auto-Tuning
**Impact:** High - Better out-of-box performance
**Effort:** Medium (~1-2 weeks)
**Why:** Most users don't tune ef_search. Auto-adjustment based on result count would improve recall for filtered queries automatically.

**Estimated ROI:** 7× (medium effort, high user satisfaction)

## Strategic Improvements (2-4 weeks, significant impact)

### RFC-0005: Query Optimizer Hints & Cost Model
**Impact:** High - Better query planning
**Effort:** Medium (~2-3 weeks)
**Why:** PostgreSQL planner sometimes chooses seq scan over index. Better cost estimation (considering ef_search, recall) would improve plan quality.

**Estimated ROI:** 6× (impacts all queries)

### RFC-0007: Advanced HNSW Neighbor Selection
**Impact:** Medium - Better recall for same memory
**Effort:** Medium (~2 weeks)
**Why:** Current neighbor selection uses simple "closest M" heuristic. Original paper proposes sophisticated diversity-based selection for better graph quality.

**Estimated ROI:** 4× (algorithmic improvement)

## Long-term Initiatives (>1 month, architectural changes)

### RFC-0006: Vector-Specific Compression
**Impact:** Medium - Reduces storage 2-3×
**Effort:** High (~1-2 months)
**Why:** TOAST compression is generic. Vector-specific algorithms (quantization, PQ) could achieve better compression ratios while maintaining search quality.

**Estimated ROI:** 3× (high effort, but significant storage savings for large datasets)

## Recommendations

### Immediate Focus (Next Quarter)
1. **RFC-0002** (Observability) - Addresses top user pain point
2. **RFC-0003** (Documentation) - Low effort, improves project quality
3. **RFC-0001** (Adaptive ef_search) - Quick win for user experience

### Next Quarter
4. **RFC-0005** (Optimizer hints) - Strategic improvement in query planning
5. **RFC-0007** (Neighbor selection) - Algorithmic enhancement

### Future Considerations
6. **RFC-0006** (Compression) - Long-term optimization
7. **RFC-0004** (Benchmarks) - Nice-to-have for transparency

## Rejected Ideas (Not Included)

### Streaming Index Builds
**Why rejected:** Current parallel builds handle large datasets well. Streaming would add complexity for marginal gains.

### Multi-Vector Queries
**Why rejected:** Can be implemented at SQL level (subqueries, CTEs). Not worth the index complexity.

### GPU Acceleration
**Why rejected:** SIMD CPU optimization already provides 2-4× speedup. GPU would require significant infrastructure (CUDA, OpenCL) and complicate deployment.

### Alternative Distance Metrics
**Why rejected:** Current 6 metrics cover 95%+ of use cases. Adding more would increase maintenance burden without clear demand.

## Success Metrics

Each RFC includes measurable success criteria:
- **RFC-0001:** 20% improvement in filtered query recall (automatic ef_search adjustment)
- **RFC-0002:** 90% of users report better troubleshooting with new metrics
- **RFC-0003:** 50% reduction in "how does this work?" GitHub issues
- **RFC-0005:** 15% reduction in queries choosing seq scan incorrectly
- **RFC-0006:** 2-3× storage reduction with <5% recall degradation
- **RFC-0007:** 5-10% recall improvement for same memory footprint

## Notes on Estimation

**Effort estimation factors:**
- Development time (coding, testing)
- Documentation (README updates, migration guides)
- Backwards compatibility (upgrade paths, deprecation)
- Review and iteration (community feedback)

**Impact estimation factors:**
- Number of users affected
- Performance/quality improvement magnitude
- Operational burden reduction
- Community demand (GitHub issues, discussions)

---

**Next Steps:** Review individual RFCs for detailed design and implementation plans.
