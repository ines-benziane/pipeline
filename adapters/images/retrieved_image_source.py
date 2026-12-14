"""Images of an exam obtained through an ExamRetriever (the PACS one in MuReport): the retriever downloads the
series into a temporary folder, the images are read into memory, then the folder is deleted.
Nothing stays on disk; the methods receive the same images as from a folder given by hand."""

import tempfile
from pathlib import Path

from dicomstack import DicomStack

from runner.ports.exam_retriever import ExamRetriever
from runner.ports.image_source import ImageSource


class RetrievedImageSource(ImageSource):
    def __init__(self, retriever: ExamRetriever):
        self.retriever = retriever

    def load(self, exam_id, series, series_uids=None):
        with tempfile.TemporaryDirectory(prefix="mureport-") as folder:
            self.retriever.retrieve_exam(exam_id, folder, series=list(series), series_uids=series_uids)
            # DicomStack reads every file's bytes now: the images survive the folder's deletion
            images = DicomStack(Path(folder) / exam_id)
        return images
