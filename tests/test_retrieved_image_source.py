"""RetrievedImageSource with a fake retriever (no PACS): it writes a few header-only DICOM files where the
real one would, sorted <exam>/<number>_<description>/."""

from pathlib import Path

import pytest
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

from adapters.images.retrieved_image_source import RetrievedImageSource
from runner.ports.exam_retriever import ExamRetriever, SeriesNotFoundError

EXAM = "CL0TEST"


def _write(folder, number, n_images=2):
    series_dir = folder / EXAM / f"{number}_SERIES"
    series_dir.mkdir(parents=True)
    for i in range(n_images):
        ds = Dataset()
        ds.file_meta = FileMetaDataset()
        ds.file_meta.MediaStorageSOPClassUID = MRImageStorage
        ds.file_meta.MediaStorageSOPInstanceUID = generate_uid()
        ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds.SOPClassUID, ds.SOPInstanceUID = MRImageStorage, ds.file_meta.MediaStorageSOPInstanceUID
        ds.PatientID, ds.SeriesNumber, ds.InstanceNumber = EXAM, number, i + 1
        ds.save_as(series_dir / f"{i}.dcm", enforce_file_format=True)


class FakeRetriever(ExamRetriever):
    def __init__(self, error=None):
        self.error = error
        self.calls = []

    def retrieve_exam(self, exam_id, destination_dir, *, series=None, series_uids=None, mode=None):
        self.calls.append((exam_id, series))
        self.folder = Path(destination_dir)
        for number in series:
            _write(self.folder, number)
        if self.error:
            raise self.error


def test_the_requested_series_are_downloaded_and_given_as_images():
    retriever = FakeRetriever()
    images = RetrievedImageSource(retriever).load(EXAM, [18, 19])

    assert retriever.calls == [(EXAM, [18, 19])]
    assert sorted(int(n) for n in images.unique("SeriesNumber")) == [18, 19]
    assert len(images) == 4


def test_no_file_is_left_on_disk_and_the_images_are_still_readable():
    retriever = FakeRetriever()
    images = RetrievedImageSource(retriever).load(EXAM, [18])

    assert not retriever.folder.exists()                                  # temporary folder deleted
    assert [int(frame["InstanceNumber"]) for frame in images] == [1, 2]   # images read from memory


def test_the_temporary_folder_is_deleted_even_when_the_download_fails():
    retriever = FakeRetriever(error=SeriesNotFoundError(EXAM, [81]))
    with pytest.raises(SeriesNotFoundError):
        RetrievedImageSource(retriever).load(EXAM, [18])

    assert not retriever.folder.exists()
