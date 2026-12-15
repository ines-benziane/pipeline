# PacsExamCatalog(ExamCatalog)
#   __init__(finder)                  → le Find à utiliser (un faux dans les tests)
#   find_related_exams(exam_id):
#      1. C-FIND STUDY sur patient_id=exam_id      → nom + date de naissance (bruts, avec ^)
#         aucun résultat     → ExamNotFoundError (existe déjà dans runner/ports/exam_catalog.py)
#         identités différentes → AmbiguousExamError (existe aussi)
#      2. C-FIND STUDY sur patient_name=ce nom brut → toutes les études de ce nom
#      3. garder celles qui ont la même date de naissance, sauf l'examen lui-même
#      4. un ExamSummary par identifiant d'examen (un examen peut être stocké en plusieurs études)
#   find_exams                        → par début d'Exam ID (CL2WH*), ou nom + date de l'examen
#   show_series                       → les séries d'un examen

from dicom.config.server_config import TelemisConfig
from dicom.services.find import Find
from dicom.services.search_criteria import SearchCriteria
from runner.ports.exam_catalog import AmbiguousExamError, ExamCatalog, ExamNotFoundError, ExamSummary, SeriesSummary

MIN_ID_START = 5     # start of an exam ID searched: at least the protocol prefix and the initials ("CL2WH")


class PacsExamCatalog(ExamCatalog):
    def __init__(self, finder=None):
        self.finder = finder or Find(TelemisConfig)

    def find_exams(self, patient_name=None, birth_date=None, exam_date=None, exam_id_start=None):
        """The exams found by the start of their exam ID ("CL2WH" -> CL2WH*), or by the patient's name AND the
        exam's date; the other date (optional) narrows down. Dates "YYYY-MM-DD". One summary per exam, most recent first.
        The name never goes further than the answer (no log, no error message)."""
        birth = (birth_date or "").replace("-", "")
        date = (exam_date or "").replace("-", "")
        if exam_id_start:
            start = exam_id_start.strip().upper()
            if len(start) < MIN_ID_START:     # "CL2" alone would bring back the whole protocol
                raise ValueError(f"at least {MIN_ID_START} characters of the exam ID are needed")
            criteria = SearchCriteria(level="STUDY", patient_id=start + "*", study_date=date or None)
        else:
            words = (patient_name or "").split()
            # an empty name matches EVERY patient; a name alone, every exam of every homonym: the exam's date too
            if not words or not date:
                raise ValueError("the name and the exam's date are both needed")
            # "le goff anne" -> LE*GOFF*ANNE*: matches "LE GOFF^ANNE" whatever separates the words on the PACS
            criteria = SearchCriteria(level="STUDY", patient_name="*".join(words).upper() + "*",
                                      study_date=date or None)

        exams = {}
        for ds in self.finder.search_data(criteria):
            # the birth date is not sent to the PACS by dicom's Find: checked here, on each answer
            if birth and str(ds.get("PatientBirthDate", "")).strip() != birth:
                continue
            if date and str(ds.get("StudyDate", "")) != date:
                continue
            exam_id = str(ds.PatientID)
            if exam_id not in exams:      # one exam can be stored as several studies
                exams[exam_id] = ExamSummary(
                    exam_id=exam_id,
                    patient_name=str(ds.get("PatientName", "")).replace("^", " ").strip(),
                    exam_date=_iso_date(str(ds.get("StudyDate", ""))),
                    description=str(ds.get("StudyDescription", "")),
                    birth_date=_iso_date(str(ds.get("PatientBirthDate", "")).strip()),
                )
        return sorted(exams.values(), key=lambda exam: exam.exam_date, reverse=True)

    def show_series(self, exam_id):
        """The series of the exam (number and description), by number. Objects without a number (structured
        reports, presentation states...) are left out: they are not images and cannot be asked for."""
        result = self.finder.search_data(SearchCriteria(level="SERIES", patient_id=exam_id))
        if not result:
            raise ExamNotFoundError(exam_id)   # also when the PACS is unreachable: Find returns [] in both cases
        series = [SeriesSummary(description=str(ds.get("SeriesDescription", "")),
                                series_id=str(ds.SeriesNumber),
                                series_instance_uid=str(ds.get("SeriesInstanceUID", "")),
                                study_instance_uid=str(ds.get("StudyInstanceUID", "")),
                                series_date=str(ds.get("SeriesDate", "")),
                                series_time=str(ds.get("SeriesTime", "")))
                  for ds in result if ds.get("SeriesNumber") not in (None, "")]
        return sorted(series, key=lambda s: int(s.series_id))

    def _related_to(self, exam_id, studies):
        """The other exams of the patient of these studies (same name and birth date), oldest first.
        `studies`: the exam's own studies, already found (asked once, used by both public methods)."""
        identities = {_identity(ds) for ds in studies}
        if len(identities) > 1:
            raise AmbiguousExamError(f"{exam_id}: {len(identities)} different identities on the PACS")
        identity = identities.pop()
        name = str(studies[0].PatientName).strip()
        # an empty name in a C-FIND matches EVERY patient: never search with it
        if not identity[0] or not identity[1]:
            raise AmbiguousExamError(f"{exam_id}: no name or no birth date on the PACS, related exams cannot be searched",
                                        hint="give the earlier exam IDs by hand")

        # 2. every study with this name; 3. same name and birth date, other exam
        related = {}
        for ds in self.finder.search_data(SearchCriteria(level="STUDY", patient_name=name)):
            other_id = str(ds.PatientID)
            if _identity(ds) != identity or other_id == exam_id:
                continue
            # 4. one exam can be stored as several studies: keep one summary per exam ID
            if other_id not in related:
                related[other_id] = ExamSummary(
                    exam_id=other_id,
                    patient_name=name.replace("^", " ").strip(),
                    exam_date=_iso_date(str(ds.get("StudyDate", ""))),
                    description=str(ds.get("StudyDescription", "")),
                )
        return sorted(related.values(), key=lambda exam: exam.exam_date)

    def find_related_exams(self, exam_id):
        """Other exams of the same patient (same name AND same birth date on the PACS), oldest first.
        The exam itself is not in the list. Error messages never contain the patient's name."""
        # 1. identity of the exam
        studies = self.finder.search_data(SearchCriteria(level="STUDY", patient_id=exam_id))
        if not studies:
            raise ExamNotFoundError(exam_id)   # also when the PACS is unreachable: Find returns [] in both cases
        return self._related_to(exam_id, studies)

    def find_prior_exams(self, exam_id):
        """The related exams done before this one (same patient, earlier study date), oldest first."""
        studies = self.finder.search_data(SearchCriteria(level="STUDY", patient_id=exam_id))
        if not studies:
            raise ExamNotFoundError(exam_id)
        exam_date = min(_iso_date(str(ds.get("StudyDate", ""))) for ds in studies)
        return [exam for exam in self._related_to(exam_id, studies) if exam.exam_date < exam_date]   # studies asked once


def _identity(ds):
    """(name, birth date) compared case-insensitively: the PACS matches names regardless of case,
    and the same patient can be stored "DOE^JANE" in one exam and "Doe^Jane" in another."""
    return str(ds.PatientName).strip().casefold(), str(ds.PatientBirthDate).strip()


def _iso_date(dicom_date):
    """DICOM "20260112" -> "2026-01-12", the format of exam_date in the JSON results."""
    if len(dicom_date) == 8:
        return f"{dicom_date[0:4]}-{dicom_date[4:6]}-{dicom_date[6:8]}"
    return dicom_date
