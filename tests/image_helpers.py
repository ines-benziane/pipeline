"""A fake image source for the runner tests: no PACS, no DICOM files; records what the runner asked."""

IMAGES = object()   # stands for the images a real source would give


class FakeImageSource:
    def __init__(self, asked, source_dir):
        self.asked, self.source_dir = asked, source_dir

    def load(self, exam_id, series, series_uids=None):
        self.asked.append((self.source_dir, exam_id, list(series)))
        return IMAGES


def fake_image_source_for(asked=None):
    """An image_source_for(source_dir) that records (source_dir, exam_id, series) for each load in `asked`."""
    asked = asked if asked is not None else []
    return lambda source_dir: FakeImageSource(asked, source_dir)


def write_series(folder, number, patient_id="EXAM001", n_images=2):
    """A few header-only MR DICOM files of one series in folder/<number>_SERIES/, as a sorted Source directory."""
    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

    series_dir = folder / f"{number}_SERIES"
    series_dir.mkdir(parents=True)
    for i in range(n_images):
        ds = Dataset()
        ds.file_meta = FileMetaDataset()
        ds.file_meta.MediaStorageSOPClassUID = MRImageStorage
        ds.file_meta.MediaStorageSOPInstanceUID = generate_uid()
        ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds.SOPClassUID, ds.SOPInstanceUID = MRImageStorage, ds.file_meta.MediaStorageSOPInstanceUID
        ds.PatientID, ds.SeriesNumber, ds.InstanceNumber = patient_id, number, i + 1
        ds.save_as(series_dir / f"{i}.dcm", enforce_file_format=True)
