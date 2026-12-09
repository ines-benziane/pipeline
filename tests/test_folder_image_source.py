"""FolderImageSource: images of the requested series read from a folder given by hand."""

import pytest
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

from adapters.images.folder_image_source import FolderImageSource
from runner.ports.exam_retriever import SeriesNotFoundError


def _write_series(folder, number, n_images=2):
    """A few header-only MR images of one series, sorted like a Source directory (<number>_<description>/)."""
    series_dir = folder / f"{number}_SERIES"
    series_dir.mkdir(parents=True)
    for i in range(n_images):
        ds = Dataset()
        ds.file_meta = FileMetaDataset()
        ds.file_meta.MediaStorageSOPClassUID = MRImageStorage
        ds.file_meta.MediaStorageSOPInstanceUID = generate_uid()
        ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds.SOPClassUID, ds.SOPInstanceUID = MRImageStorage, ds.file_meta.MediaStorageSOPInstanceUID
        ds.PatientID, ds.SeriesNumber, ds.InstanceNumber = "CL0TEST", number, i + 1
        ds.save_as(series_dir / f"{i}.dcm", enforce_file_format=True)


@pytest.fixture
def source_dir(tmp_path):
    for number in (15, 18, 19):
        _write_series(tmp_path, number)
    return tmp_path


def test_only_the_requested_series_are_given(source_dir):
    images = FolderImageSource(source_dir).load("CL0TEST", [18, 19])

    assert sorted(int(n) for n in images.unique("SeriesNumber")) == [18, 19]
    assert len(images) == 4


def test_a_series_missing_from_the_folder_is_the_same_error_as_on_the_pacs(source_dir):
    with pytest.raises(SeriesNotFoundError) as error:
        FolderImageSource(source_dir).load("CL0TEST", [18, 81])
    assert error.value.missing == [81]
