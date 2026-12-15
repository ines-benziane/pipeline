from abc import ABC, abstractmethod
from dataclasses import dataclass

from runner.domain.errors import PipelineError


class ExamCatalogError(PipelineError):
    """Base class for all cataloging failures."""


class ExamNotFoundError(ExamCatalogError):
    """No results for the exam."""
    def __init__(self, exam_id):
        super().__init__(f"No results found for exam_id {exam_id}")
        self.exam_id = exam_id

class SourceUnavailableError(ExamCatalogError):
    """The imaging data source could not be reached - nothing to look up"""
    def __init__(self, reason):
        super().__init__(f"Unavailable source : {reason}")
        self.reason = reason

class NoExamForPatientError(ExamCatalogError):
    """No exam matches the given patient name and date."""

class AmbiguousExamError(ExamCatalogError):
    """Several exams match the given patient name and date."""

@dataclass
class ExamSummary():
    exam_id : str
    patient_name : str
    exam_date : str
    description : str
    birth_date : str = ""      # "YYYY-MM-DD"; shown to tell homonyms apart, never written in a file


@dataclass
class SeriesSummary():
    """One series of an exam on the PACS. The technicien sees the number and the description (and the series
    date and time when two studies of the exam use the same number); the UIDs tell them apart, never shown."""
    description : str
    series_id : str
    series_instance_uid : str = ""
    study_instance_uid : str = ""
    series_date : str = ""
    series_time : str = ""


class ExamCatalog(ABC):
    @abstractmethod
    def find_exams(self, patient_name=None, birth_date=None, exam_date=None, exam_id_start=None) -> list[ExamSummary]:
        """The exams found by the start of their exam ID, or by the patient's name and the exam's date;
        birth_date narrows down. Dates "YYYY-MM-DD". Most recent first."""
        ...
    @abstractmethod
    def find_related_exams(self, exam_id) -> list[ExamSummary]:
        """Takes an exam ID. Returns a list of exams from the same patient"""
        ...
    @abstractmethod
    def find_prior_exams(self, exam_id) -> list[ExamSummary]:
        """Takes an exam ID. Returns the exams of the same patient done BEFORE it, oldest first:
        the ones a report can compare to (a later exam is not a prior exam)."""
        ...
    @abstractmethod
    def show_series(self, exam_id) -> list[SeriesSummary]:
        """Takes an exam_ID. Returns a list of the series it contains"""