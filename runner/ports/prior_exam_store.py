"""Port PriorExamStore: keep the prior exam chosen for each exam, without saying where."""

from runner.domain.prior_exam import PriorExamChoice
from abc import ABC, abstractmethod

class PriorExamStore(ABC):
    @abstractmethod
    def save(self, choice: PriorExamChoice) -> None:
        """Keep the prior exam chosen for choice.exam_id, replacing an earlier choice."""
    @abstractmethod
    def load(self, exam_id: str) -> PriorExamChoice | None:
        """The prior exam chosen for this exam, or None if none was chosen."""

