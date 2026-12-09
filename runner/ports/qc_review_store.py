"""Port QCReviewStore: what can be asked to a store of QC reviews (save one, list those of a block),
without saying where they are kept. The window and the report generator only know this port."""

from abc import ABC, abstractmethod

from runner.domain.errors import PipelineError
from runner.domain.qc_review import QCReview


class QCReviewStoreError(PipelineError):
    """A QC review could not be saved or read back."""


class QCReviewStore(ABC):
    @abstractmethod
    def save(self, qc: QCReview) -> None:
        """Keep the QC. Saving again a QC with the same qc_id replaces it."""
        ...

    @abstractmethod
    def list_for_block(self, exam_id: str, segment: str, method: str) -> list[QCReview]:
        """All the QCs kept for one block (exam x segment x method), in any order. Empty list if none."""
        ...

    @abstractmethod
    def report_run_id(self, exam_id: str, segment: str, method: str) -> str | None:
        """job_id of the run whose results the report reads for this block: the run worth checking.
        None if the block has no results, or results written before runs recorded their job_id."""
        ...
