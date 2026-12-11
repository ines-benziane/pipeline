"""Port ReportChoiceStore: keep what the user left out of each exam's report, without saying where."""

from abc import ABC, abstractmethod

from runner.domain.report_plan import ReportChoice


class ReportChoiceStore(ABC):
    @abstractmethod
    def save(self, choice: ReportChoice) -> None:
        """Keep the choice for choice.exam_id, replacing an earlier one."""

    @abstractmethod
    def load(self, exam_id: str) -> ReportChoice | None:
        """The choice made for this exam's report, or None if the user never changed anything."""
