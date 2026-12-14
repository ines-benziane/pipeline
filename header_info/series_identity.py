"""Which DICOM series a result comes from: series numbers, SeriesInstanceUID and StudyInstanceUID, read in the
headers of the processed images and written in the result JSON metadata by the methods.

The pseudonymisation keeps these fields: they are the same as on the PACS."""


def series_identity(stack):
    """{"series_numbers": [18, 19], "series_uids": [...], "study_uid": "..."} of the processed images.
    study_uid is None when the images come from several studies (or have none)."""
    series_numbers = [int(number) for number in stack.unique("SeriesNumber")]
    series_uids = [str(uid) for uid in stack.unique("SeriesInstanceUID")]
    try:
        study_uid = stack.single("StudyInstanceUID", default=None)
    except ValueError:      # several studies in the selected images: none is trusted
        study_uid = None
    return {"series_numbers": sorted(series_numbers),
            "series_uids": series_uids,
            "study_uid": str(study_uid) if study_uid is not None else None}
