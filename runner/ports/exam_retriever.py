from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from datetime import datetime

from runner.domain.errors import PipelineError

class ExamRetrieverError(PipelineError):
    """Base class for all retrieval failures."""

class ExamNotFoundError(ExamRetrieverError):
    """No results for the exam."""
    def __init__(self, exam_id):
        super().__init__(f"No results found for exam_id {exam_id}")
        self.exam_id = exam_id

class SourceUnavailableError(ExamRetrieverError):
    """The exam data could not be reached - nothing to retrieve"""
    def __init__(self, reason):
        super().__init__(f"Unavailable source : {reason}")
        self.reason = reason 

class SeriesNotFoundError(ExamRetrieverError):
    """Some requested series are not in the exam: nothing was retrieved."""
    def __init__(self, exam_id, missing):
        super().__init__(f"Series {', '.join(map(str, missing))} not found for exam {exam_id}")
        self.exam_id = exam_id
        self.missing = missing

class DuplicateSeriesError(ExamRetrieverError):
    """A requested series number is used by several studies of the exam (one exam can gather several studies,
    each numbering its series from 1): the number alone cannot tell which one, nothing was retrieved."""
    def __init__(self, exam_id, duplicates):
        detail = "; ".join(f"{n}: {', '.join(descriptions)}" for n, descriptions in duplicates.items())
        super().__init__(f"Series number used by several studies of exam {exam_id} ({detail})",
                         hint="choose the series with the Choisir button next to Series in MuReport, "
                              "or use a Source directory")
        self.exam_id = exam_id
        self.duplicates = duplicates

class IncompleteRetrievalError(ExamRetrieverError):
    """Exam retrieval incomplete."""
    def __init__(self, expected_series, received_series):
        super().__init__(f"Incomplete retrieval. Expected series: {len(expected_series)}. Received series : {len(received_series)}")
        self.expected_series = expected_series 
        self.received_series = received_series 

class DeidentificationError(ExamRetrieverError):
    """Deidentification failed"""
    def __init__(self, reason):
        super().__init__(f"De-identification fails : {reason}")
        self.reason = reason 

class DeidentificationMode(Enum):
    ANONYMIZE = "anonymize"
    PSEUDONYMIZE = "pseudonymize"
    CLINICAL = "clinical"

@dataclass 
class RetrievedSeries():
    """Show the retrieved series: id, number of files, directory"""
    series_id : str
    number_of_files : int
    series_directory : str
    
@dataclass
class ExamRetrievalResult():
    """Show the result of retrieve_exam : exam_id, directory destination, list of series retrieved, 
    de-identification mode, date and time"""
    exam_id : str
    destination_dir : str
    series_retrieved : list[RetrievedSeries]
    deidentification_mode : DeidentificationMode
    time : datetime

class ExamRetriever(ABC):
    @abstractmethod
    def retrieve_exam(self, exam_id, destination_dir, *, series=None, series_uids=None,
                      mode=DeidentificationMode.CLINICAL) -> ExamRetrievalResult :
        """
        Retrieve the given series of the exam, de-identified according to `mode`, into destination_dir.
        series: numbers of the series to retrieve; None retrieves the whole exam.
        series_uids: {number: SeriesInstanceUID} for the numbers used by several studies of the exam: which one.
        mode: an adapter may support only some modes; an unsupported one raises NotImplementedError.    

        Raises:
            ExamNotFoundError: exam_id does not match any known exam.
            SeriesNotFoundError: a requested series is not in the exam (checked before any transfer).
            DuplicateSeriesError: a requested series number is used by several studies of the exam.
            SourceUnavailableError: the exam data could not be reached.
            IncompleteRetrievalError: a requested series was not received.
            DeidentificationError: de-identification failed for at least one file.
        """
        ...
