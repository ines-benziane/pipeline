"""Where a run's images come from, decided outside the runner (which only knows the ImageSource port)."""

from adapters.images.folder_image_source import FolderImageSource
from adapters.pacs.pacs_exam_cli_retriever import PacsExamCliRetriever
from adapters.images.retrieved_image_source import RetrievedImageSource


def image_source_for(source_dir):
    """The folder given by hand if any (fallback), else the PACS (nominal path)."""
    return FolderImageSource(source_dir) if source_dir else RetrievedImageSource(PacsExamCliRetriever())
