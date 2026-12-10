"""BlockSeries associates a block (exam x segment x method) to the series needed for this block.
PriorExamChoice gathers information about the chosen prior exam"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from runner.domain.qc_review import SectionFate, latest_validated, section_plan
from collections import Counter

@dataclass(frozen=True)
class BlockSeries:
    series : tuple[int, ...]
    seg_series : tuple[int, ...] = ()

class BlockState(Enum):
    READY = "ready"
    QC_TO_DO = "qc_to_do"
    NOT_COMPUTED = "not_computed"

@dataclass(frozen=True)
class PriorExamChoice:
    exam_id : str 
    prior_id : str
    prior_date : str
    prior_series : dict[tuple[str, str], BlockSeries]
    chosen_by : str
    chosen_at : datetime

def block_state(run_id, qcs):
    """Tell whether a block of the prior exam is ready, needs its QC, or must be computed."""
    if run_id is None :
        return BlockState.NOT_COMPUTED
    run_qcs = [qc for qc in qcs if qc.job_id == run_id]
    if section_plan(latest_validated(run_qcs)).fate is SectionFate.SHOWN:
        return BlockState.READY
    return BlockState.QC_TO_DO

class SeriesProblem(Enum):
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"

@dataclass(frozen=True)
class SeriesMatch:
    """The prior exam's series found for a block, or why none could be chosen"""
    series : tuple[int, ...]
    problem : SeriesProblem | None = None 

def match_series(wanted, prior):
    """Find, in the prior exam, the series with the same description as the current block's.
    wanted: descriptions of the current block's series, e.g. ["VIBE_3TE_CUISSES", "VIBE_3TE_CUISSES"]
    prior: the prior exam's series, {number: description}."""
    found = []
    for description, count in Counter(_same_name(d) for d in wanted).items():
        numbers = sorted(n for n, d in prior.items() if d is not None and _same_name(d) == description)
        if len(numbers) < count:
            return SeriesMatch((), SeriesProblem.MISSING)
        if len(numbers) > count:
            return SeriesMatch((), SeriesProblem.AMBIGUOUS)
        found.extend(numbers)
    return SeriesMatch(tuple(sorted(found)))


def _same_name(description):
    """A series description compared as the MR console writes it over the years: "VIBE_3TE CUISSES" and
    "VIBE_3TE_CUISSES" are the same sequence (case, spaces and underscores ignored)."""
    return " ".join(description.replace("_", " ").casefold().split())
