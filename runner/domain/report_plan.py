"""What a report will contain, block by block, and what the user chose to leave out of it.

The report is built from what exists (results, their QC, the doctor's notes, the chosen prior exam); the user sees
this plan before generating and may leave blocks and notes out. That choice is kept per exam, so generating again
gives the same report. The QC stays a safeguard: a block whose QC does not let it appear cannot be put back."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Availability(Enum):
    """Whether a block's results can appear in the report."""
    SHOWN = "shown"                  # computed, QC validated and accepted
    NOT_CHECKED = "not_checked"      # computed, no validated QC of the run the report reads
    REJECTED = "rejected"            # computed, its QC removes it
    NO_RESULT = "no_result"          # never computed (or computed before runs recorded their job_id)


@dataclass(frozen=True)
class ReportChoice:
    """What the user left out of the report of an exam (kept: generating again gives the same report).
    Blocks and notes are (segment, method); anything not listed is in the report when it can be."""
    exam_id : str
    left_out_blocks : tuple[tuple[str, str], ...] = ()
    left_out_notes : tuple[tuple[str, str], ...] = ()
    chosen_by : str = ""
    chosen_at : datetime | None = None


@dataclass(frozen=True)
class BlockPlan:
    """One block of the report as it will be generated."""
    segment : str
    method : str
    availability : Availability
    run_id : str | None              # the run whose results the report reads
    included : bool                  # available and not left out by the user
    has_note : bool
    note_included : bool             # a note exists and is not left out (printed under the section, or under
                                     # "no result" when the section does not appear)
    prior_shown : bool               # the chosen prior exam's block can be compared (computed and QC validated)


def plan_block(segment, method, availability, run_id, has_note, prior_shown, choice):
    """The plan of one block, from what exists and from the user's choice (None: nothing left out)."""
    block = (segment, method)
    left_out = choice.left_out_blocks if choice else ()
    notes_out = choice.left_out_notes if choice else ()
    included = availability is Availability.SHOWN and block not in left_out
    note_included = has_note and block not in notes_out and block not in left_out   # a block left out takes its note
    return BlockPlan(segment, method, availability, run_id, included, has_note, note_included,
                     prior_shown and included)
