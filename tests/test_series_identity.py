"""Which DICOM series a result comes from: headers -> result JSON metadata (header_info/series_identity.py)."""

import json

from header_info.series_identity import series_identity


class FakeStack:
    """Stands for a DicomStack: one dict of headers per image; unique() and single() as in dicomstack."""

    def __init__(self, *images):
        self.images = images

    def _values(self, field):
        return [image[field] for image in self.images if field in image]

    def unique(self, field):
        return sorted(set(self._values(field)))

    def single(self, field, default=...):
        values = set(self._values(field))
        if not values and default is not ...:
            return default
        if len(values) != 1:
            raise ValueError(f"Multiple values found for {field}")
        return values.pop()


def _image(number, series_uid, study_uid="1.2.study"):
    return {"SeriesNumber": number, "SeriesInstanceUID": series_uid, "StudyInstanceUID": study_uid}


def test_a_dixon_section_gives_its_two_series_and_its_study():
    stack = FakeStack(_image(19, "1.2.s19"), _image(18, "1.2.s18"), _image(18, "1.2.s18"))

    identity = series_identity(stack)

    assert identity == {"series_numbers": [18, 19], "series_uids": ["1.2.s18", "1.2.s19"], "study_uid": "1.2.study"}
    json.dumps(identity)                          # goes in the result JSON as it is


def test_images_from_two_studies_give_no_study():
    stack = FakeStack(_image(13, "1.2.a", study_uid="1.2.studyA"), _image(14, "1.2.b", study_uid="1.2.studyB"))

    assert series_identity(stack)["study_uid"] is None


def test_headers_without_these_fields_give_empty_values():
    assert series_identity(FakeStack({})) == {"series_numbers": [], "series_uids": [], "study_uid": None}
