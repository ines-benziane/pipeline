"""Images of an exam read from a folder given by hand (Source directory): the fallback when the PACS
cannot be used. The methods receive the same images as from the PACS."""

from dicomstack import DicomStack

from runner.ports.image_source import ImageSource
from runner.ports.exam_retriever import SeriesNotFoundError


class FolderImageSource(ImageSource):
    def __init__(self, source_dir):
        self.source_dir = source_dir

    def load(self, exam_id, series, series_uids=None):
        """series_uids: not used, a folder given by hand holds one study."""
        stack = DicomStack(self.source_dir)
        present = {int(n) for n in stack.unique("SeriesNumber")}
        missing = [n for n in series if n not in present]
        if missing:
            raise SeriesNotFoundError(exam_id, missing)   # same error as a typo against the PACS
        return stack(SeriesNumber=list(series))
