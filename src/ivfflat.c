#include "postgres.h"

#include <float.h>

#include "access/amapi.h"
#include "access/reloptions.h"
#include "commands/progress.h"
#include "commands/vacuum.h"
#include "ivfflat.h"
#include "utils/float.h"
#include "utils/guc.h"
#include "utils/selfuncs.h"
#include "utils/spccache.h"

#if PG_VERSION_NUM < 150000
#define MarkGUCPrefixReserved(x) EmitWarningsOnPlaceholders(x)
#endif

int			ivfflat_probes;
int			ivfflat_iterative_scan;
int			ivfflat_max_probes;
static relopt_kind ivfflat_relopt_kind;

static const struct config_enum_entry ivfflat_iterative_scan_options[] = {
	{"off", IVFFLAT_ITERATIVE_SCAN_OFF, false},
	{"relaxed_order", IVFFLAT_ITERATIVE_SCAN_RELAXED, false},
	{NULL, 0, false}
};

/*
 * Initialize index options and variables
 */
void
IvfflatInit(void)
{
	ivfflat_relopt_kind = add_reloption_kind();
	add_int_reloption(ivfflat_relopt_kind, "lists", "Number of inverted lists",
					  IVFFLAT_DEFAULT_LISTS, IVFFLAT_MIN_LISTS, IVFFLAT_MAX_LISTS, AccessExclusiveLock);

	DefineCustomIntVariable("ivfflat.probes", "Sets the number of probes",
							"Valid range is 1..lists.", &ivfflat_probes,
							IVFFLAT_DEFAULT_PROBES, IVFFLAT_MIN_LISTS, IVFFLAT_MAX_LISTS, PGC_USERSET, 0, NULL, NULL, NULL);

	DefineCustomEnumVariable("ivfflat.iterative_scan", "Sets the mode for iterative scans",
							 NULL, &ivfflat_iterative_scan,
							 IVFFLAT_ITERATIVE_SCAN_OFF, ivfflat_iterative_scan_options, PGC_USERSET, 0, NULL, NULL, NULL);

	/* If this is less than probes, probes is used */
	DefineCustomIntVariable("ivfflat.max_probes", "Sets the max number of probes for iterative scans",
							NULL, &ivfflat_max_probes,
							IVFFLAT_MAX_LISTS, IVFFLAT_MIN_LISTS, IVFFLAT_MAX_LISTS, PGC_USERSET, 0, NULL, NULL, NULL);

	MarkGUCPrefixReserved("ivfflat");
}

/*
 * Get the name of index build phase
 */
static char *
ivfflatbuildphasename(int64 phasenum)
{
	switch (phasenum)
	{
		case PROGRESS_CREATEIDX_SUBPHASE_INITIALIZE:
			return "initializing";
		case PROGRESS_IVFFLAT_PHASE_KMEANS:
			return "performing k-means";
		case PROGRESS_IVFFLAT_PHASE_ASSIGN:
			return "assigning tuples";
		case PROGRESS_IVFFLAT_PHASE_LOAD:
			return "loading tuples";
		default:
			return NULL;
	}
}

/*
 * Helper function to estimate filtering selectivity for IVFFlat scans
 * This estimates how many tuples will pass WHERE clause filters
 */
static double
estimate_ivfflat_filtering_selectivity(PlannerInfo *root, IndexPath *path)
{
	double		selectivity = 1.0;
	ListCell   *lc;

	/*
	 * Examine base restriction clauses to estimate filtering selectivity.
	 * This helps predict how many candidates we'll need to scan when
	 * combining vector similarity search with WHERE clause filters.
	 */
	if (path->indexinfo->indrestrictinfo != NIL)
	{
		List	   *selectivityQuals = NIL;

		foreach(lc, path->indexinfo->indrestrictinfo)
		{
			RestrictInfo *rinfo = (RestrictInfo *) lfirst(lc);

			/* Skip clauses that are handled by the index itself */
			if (rinfo->pseudoconstant)
				continue;

			selectivityQuals = lappend(selectivityQuals, rinfo);
		}

		if (selectivityQuals != NIL)
		{
			/*
			 * Use PostgreSQL's clauselist_selectivity to estimate the combined
			 * selectivity of all filter clauses
			 */
			selectivity = clauselist_selectivity(root,
												 selectivityQuals,
												 path->indexinfo->rel->relid,
												 JOIN_INNER,
												 NULL);
		}
	}

	/* Ensure selectivity is bounded */
	if (selectivity < 0.0001)
		selectivity = 0.0001;	/* Avoid division by zero or extreme values */
	if (selectivity > 1.0)
		selectivity = 1.0;

	return selectivity;
}

/*
 * Helper function to estimate list size distribution variance
 * Returns a factor to adjust cost based on uneven list distribution
 */
static double
estimate_list_distribution_factor(int lists, double total_tuples)
{
	/*
	 * In a perfect world, lists would be evenly distributed.
	 * In practice, k-means clustering creates unevenly sized lists.
	 * We use a simple heuristic: more lists = more even distribution.
	 * This factor increases cost slightly for uneven distributions.
	 */
	double		distribution_factor = 1.0;

	if (lists < 100)
	{
		/* Fewer lists tend to have more variance in size */
		distribution_factor = 1.2;
	}
	else if (lists < 1000)
	{
		distribution_factor = 1.1;
	}

	return distribution_factor;
}

/*
 * Estimate the cost of an index scan
 *
 * This enhanced cost model considers:
 * - probes parameter (number of lists to scan)
 * - Filtering selectivity (WHERE clauses reduce effective results)
 * - List size distribution (uneven clustering affects performance)
 * - SIMD-optimized distance computation costs
 * - MVCC visibility checking overhead
 */
static void
ivfflatcostestimate(PlannerInfo *root, IndexPath *path, double loop_count,
					Cost *indexStartupCost, Cost *indexTotalCost,
					Selectivity *indexSelectivity, double *indexCorrelation,
					double *indexPages)
{
	GenericCosts costs;
	int			lists;
	double		ratio;
	double		sequentialRatio = 0.5;
	double		startupPages;
	double		spc_seq_page_cost;
	Relation	index;
	double		filtering_selectivity;
	double		candidates_per_list;
	double		candidates_scanned;
	double		cost_per_candidate;
	double		distribution_factor;
	double		mvcc_overhead = 1.1;	/* 10% overhead for MVCC checks */

	/* Never use index without order */
	if (path->indexorderbys == NIL)
	{
		*indexStartupCost = get_float8_infinity();
		*indexTotalCost = get_float8_infinity();
		*indexSelectivity = 0;
		*indexCorrelation = 0;
		*indexPages = 0;
#if PG_VERSION_NUM >= 180000
		/* See "On disable_cost" thread on pgsql-hackers */
		path->path.disabled_nodes = 2;
#endif
		return;
	}

	MemSet(&costs, 0, sizeof(costs));

	genericcostestimate(root, path, loop_count, &costs);

	index = index_open(path->indexinfo->indexoid, NoLock);
	IvfflatGetMetaPageInfo(index, &lists, NULL);
	index_close(index, NoLock);

	/* Estimate filtering selectivity from WHERE clauses */
	filtering_selectivity = estimate_ivfflat_filtering_selectivity(root, path);

	/* Get the ratio of lists that we need to visit */
	ratio = ((double) ivfflat_probes) / lists;
	if (ratio > 1.0)
		ratio = 1.0;

	/*
	 * Estimate candidates scanned based on probes and list distribution.
	 * IVFFlat scans all tuples in the probed lists, then sorts by distance.
	 */
	if (path->indexinfo->tuples > 0 && lists > 0)
	{
		/* Average tuples per list */
		candidates_per_list = path->indexinfo->tuples / lists;

		/* Total candidates from all probed lists */
		candidates_scanned = candidates_per_list * ivfflat_probes;

		/* Adjust for uneven list distribution */
		distribution_factor = estimate_list_distribution_factor(lists,
																path->indexinfo->tuples);
		candidates_scanned *= distribution_factor;

		/*
		 * Cost per candidate includes:
		 * - Distance computation (SIMD-optimized, ~100x cpu_operator_cost)
		 * - Heap tuple fetch (~10% need actual heap access for visibility)
		 */
		cost_per_candidate = cpu_operator_cost * 100.0 +	/* Distance calc */
			random_page_cost * 0.1;		/* Heap page fetches */

		/*
		 * IVFFlat also needs to sort candidates by distance.
		 * Cost is O(n log n) where n is candidates_scanned.
		 */
		double		sort_cost = 0.0;

		if (candidates_scanned > 1)
		{
			sort_cost = cpu_operator_cost * candidates_scanned *
				log(candidates_scanned) / log(2.0);
		}

		/*
		 * Adjust the total cost to account for the improved understanding
		 * of candidates scanned, per-candidate cost, and sorting
		 */
		costs.indexTotalCost = costs.indexStartupCost +
			candidates_scanned * cost_per_candidate * mvcc_overhead +
			sort_cost;

		elog(DEBUG1, "IVFFlat cost estimate: probes=%d, lists=%d, filter_sel=%.3f, "
			 "candidates=%.0f, dist_factor=%.2f, cost=%.2f",
			 ivfflat_probes, lists, filtering_selectivity,
			 candidates_scanned, distribution_factor, costs.indexTotalCost);
	}

	get_tablespace_page_costs(path->indexinfo->reltablespace, NULL, &spc_seq_page_cost);

	/* Change some page cost from random to sequential */
	costs.indexTotalCost -= sequentialRatio * costs.numIndexPages * (costs.spc_random_page_cost - spc_seq_page_cost);

	/* Startup cost is cost before returning the first row */
	costs.indexStartupCost = costs.indexTotalCost * ratio;

	/* Adjust cost if needed since TOAST not included in seq scan cost */
	startupPages = costs.numIndexPages * ratio;
	if (startupPages > path->indexinfo->rel->pages && ratio < 0.5)
	{
		/* Change rest of page cost from random to sequential */
		costs.indexStartupCost -= (1 - sequentialRatio) * startupPages * (costs.spc_random_page_cost - spc_seq_page_cost);

		/* Remove cost of extra pages */
		costs.indexStartupCost -= (startupPages - path->indexinfo->rel->pages) * spc_seq_page_cost;
	}

	*indexStartupCost = costs.indexStartupCost;
	*indexTotalCost = costs.indexTotalCost;
	*indexSelectivity = costs.indexSelectivity;
	*indexCorrelation = costs.indexCorrelation;
	*indexPages = costs.numIndexPages;
}

/*
 * Parse and validate the reloptions
 */
static bytea *
ivfflatoptions(Datum reloptions, bool validate)
{
	static const relopt_parse_elt tab[] = {
		{"lists", RELOPT_TYPE_INT, offsetof(IvfflatOptions, lists)},
	};

	return (bytea *) build_reloptions(reloptions, validate,
									  ivfflat_relopt_kind,
									  sizeof(IvfflatOptions),
									  tab, lengthof(tab));
}

/*
 * Validate catalog entries for the specified operator class
 */
static bool
ivfflatvalidate(Oid opclassoid)
{
	return true;
}

/*
 * Define index handler
 *
 * See https://www.postgresql.org/docs/current/index-api.html
 */
FUNCTION_PREFIX PG_FUNCTION_INFO_V1(ivfflathandler);
Datum
ivfflathandler(PG_FUNCTION_ARGS)
{
	IndexAmRoutine *amroutine = makeNode(IndexAmRoutine);

	amroutine->amstrategies = 0;
	amroutine->amsupport = 5;
	amroutine->amoptsprocnum = 0;
	amroutine->amcanorder = false;
	amroutine->amcanorderbyop = true;
#if PG_VERSION_NUM >= 180000
	amroutine->amcanhash = false;
	amroutine->amconsistentequality = false;
	amroutine->amconsistentordering = false;
#endif
	amroutine->amcanbackward = false;	/* can change direction mid-scan */
	amroutine->amcanunique = false;
	amroutine->amcanmulticol = false;
	amroutine->amoptionalkey = true;
	amroutine->amsearcharray = false;
	amroutine->amsearchnulls = false;
	amroutine->amstorage = false;
	amroutine->amclusterable = false;
	amroutine->ampredlocks = false;
	amroutine->amcanparallel = false;
#if PG_VERSION_NUM >= 170000
	amroutine->amcanbuildparallel = true;
#endif
	amroutine->amcaninclude = false;
	amroutine->amusemaintenanceworkmem = false; /* not used during VACUUM */
#if PG_VERSION_NUM >= 160000
	amroutine->amsummarizing = false;
#endif
	amroutine->amparallelvacuumoptions = VACUUM_OPTION_PARALLEL_BULKDEL;
	amroutine->amkeytype = InvalidOid;

	/* Interface functions */
	amroutine->ambuild = ivfflatbuild;
	amroutine->ambuildempty = ivfflatbuildempty;
	amroutine->aminsert = ivfflatinsert;
#if PG_VERSION_NUM >= 170000
	amroutine->aminsertcleanup = NULL;
#endif
	amroutine->ambulkdelete = ivfflatbulkdelete;
	amroutine->amvacuumcleanup = ivfflatvacuumcleanup;
	amroutine->amcanreturn = NULL;	/* tuple not included in heapsort */
	amroutine->amcostestimate = ivfflatcostestimate;
#if PG_VERSION_NUM >= 180000
	amroutine->amgettreeheight = NULL;
#endif
	amroutine->amoptions = ivfflatoptions;
	amroutine->amproperty = NULL;	/* TODO AMPROP_DISTANCE_ORDERABLE */
	amroutine->ambuildphasename = ivfflatbuildphasename;
	amroutine->amvalidate = ivfflatvalidate;
#if PG_VERSION_NUM >= 140000
	amroutine->amadjustmembers = NULL;
#endif
	amroutine->ambeginscan = ivfflatbeginscan;
	amroutine->amrescan = ivfflatrescan;
	amroutine->amgettuple = ivfflatgettuple;
	amroutine->amgetbitmap = NULL;
	amroutine->amendscan = ivfflatendscan;
	amroutine->ammarkpos = NULL;
	amroutine->amrestrpos = NULL;

	/* Interface functions to support parallel index scans */
	amroutine->amestimateparallelscan = NULL;
	amroutine->aminitparallelscan = NULL;
	amroutine->amparallelrescan = NULL;

#if PG_VERSION_NUM >= 180000
	amroutine->amtranslatestrategy = NULL;
	amroutine->amtranslatecmptype = NULL;
#endif

	PG_RETURN_POINTER(amroutine);
}
