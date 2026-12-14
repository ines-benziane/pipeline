"""Port ImageSource: give the images of some series of an exam, ready for a method to compute on.
The methods receive images, never a location: whether they come from the PACS or from a folder
is the adapter's business (adapters/images/folder_image_source.py and the PACS one)."""

from abc import ABC, abstractmethod

from dicomstack import DicomStack

from runner.ports.exam_retriever import ExamNotFoundError, IncompleteRetrievalError, SeriesNotFoundError  # noqa: F401 (raised by the adapters)


class ImageSource(ABC):
    @abstractmethod
    def load(self, exam_id, series, series_uids=None) -> DicomStack:
        """Images of the given series of the exam, already loaded (nothing left to read once returned).
        series: numbers of the series a run needs (its Series + Segmentation series).
        series_uids: {number: SeriesInstanceUID} chosen in MuReport's list, for a number used by several studies.

        Raises:
            ExamNotFoundError: exam_id does not match any known exam.
            SeriesNotFoundError: a requested series is not in the exam.
            IncompleteRetrievalError: a requested series could not be received.
        """
        ...
