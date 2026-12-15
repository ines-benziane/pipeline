"""PacsExamCatalog with a fake C-FIND (no PACS): the series of an exam, and the other exams of the same patient."""

from fnmatch import fnmatchcase
from types import SimpleNamespace

import pytest

from adapters.pacs.pacs_exam_catalog import PacsExamCatalog
from runner.ports.exam_catalog import AmbiguousExamError, ExamNotFoundError, SeriesSummary

NAME, BIRTH = "DOE^JANE", "19800101"


class FakeFind:
    """Answers C-FIND queries from a list of studies {PatientID, PatientName, PatientBirthDate, StudyDate,
    StudyDescription, series: {number: description}}."""
    def __init__(self, studies):
        self.studies = studies
        self.asked = []
        self.dates = []

    def search_data(self, criteria):
        self.asked.append((criteria.level, criteria.patient_id, criteria.patient_name))
        if criteria.level == "SERIES":
            return [_Answer(SeriesNumber=n, SeriesDescription=d)
                    for s in self.studies if s["PatientID"] == criteria.patient_id for n, d in s["series"].items()]
        self.dates.append(criteria.study_date)
        # wildcards (*) as on the PACS, names compared case-insensitively
        matching = [s for s in self.studies
                    if (criteria.patient_id and fnmatchcase(s["PatientID"], criteria.patient_id))
                    or (criteria.patient_name and fnmatchcase(s["PatientName"].casefold(), criteria.patient_name.casefold()))]
        matching = [s for s in matching if not criteria.study_date or s["StudyDate"] == criteria.study_date]
        return [_Answer(**{k: v for k, v in study.items() if k != "series"}) for study in matching]


class _Answer(SimpleNamespace):
    """One C-FIND answer: attributes plus .get, like a pydicom Dataset."""
    def get(self, key, default=None):
        return getattr(self, key, default)


def _study(exam_id, date, series=None, name=NAME, birth=BIRTH, description="IRM MUSCULAIRE"):
    return {"PatientID": exam_id, "PatientName": name, "PatientBirthDate": birth, "StudyDate": date,
            "StudyDescription": description, "series": series or {}}


# --- show_series

def test_series_are_listed_by_number_with_their_description():
    find = FakeFind([_study("CL0TEST", "20261203", {19: "VIBE_3TE_CUISSES", 15: "T2mapping CUISSES", 18: "VIBE_3TE_CUISSES"})])

    series = PacsExamCatalog(find).show_series("CL0TEST")

    assert series == [SeriesSummary("T2mapping CUISSES", "15"), SeriesSummary("VIBE_3TE_CUISSES", "18"),
                      SeriesSummary("VIBE_3TE_CUISSES", "19")]
    assert find.asked == [("SERIES", "CL0TEST", None)]


def test_objects_without_a_series_number_are_left_out():
    """Seen on the station: a structured report stored with the exam has no SeriesNumber."""
    find = FakeFind([_study("CL0TEST", "20261203", {18: "VIBE_3TE_CUISSES", None: "SR", "": "Presentation"})])
    assert [s.series_id for s in PacsExamCatalog(find).show_series("CL0TEST")] == ["18"]


def test_series_of_an_unknown_exam():
    with pytest.raises(ExamNotFoundError):
        PacsExamCatalog(FakeFind([])).show_series("NOPE")


# --- find_related_exams

def test_other_exams_of_the_same_patient_oldest_first_without_the_exam_itself():
    find = FakeFind([_study("CL0TEST", "20261203"), _study("CL0B", "20250612"), _study("CL0A", "20240108"),
                     _study("CL0X", "20230101", birth="19990101")])          # same name, other person

    related = PacsExamCatalog(find).find_related_exams("CL0TEST")

    assert [(e.exam_id, e.exam_date) for e in related] == [("CL0A", "2024-01-08"), ("CL0B", "2025-06-12")]


def test_an_exam_stored_as_several_studies_appears_once():
    find = FakeFind([_study("CL0TEST", "20261203"), _study("CL0B", "20250612"), _study("CL0B", "20250612")])
    assert [e.exam_id for e in PacsExamCatalog(find).find_related_exams("CL0TEST")] == ["CL0B"]


def test_no_name_on_the_pacs_never_searches_every_patient():
    """An empty name in a C-FIND would match every patient of the PACS."""
    with pytest.raises(AmbiguousExamError):
        PacsExamCatalog(FakeFind([_study("CL0TEST", "20261203", name="")])).find_related_exams("CL0TEST")


def test_related_exams_of_an_unknown_exam():
    with pytest.raises(ExamNotFoundError):
        PacsExamCatalog(FakeFind([])).find_related_exams("NOPE")


def test_prior_exams_are_only_the_earlier_ones():
    """A later exam of the same patient is not a prior exam: the report would compare backwards."""
    find = FakeFind([_study("CL0TEST", "20250612"), _study("CL0OLD", "20240108"), _study("CL0NEW", "20261203")])
    assert [e.exam_id for e in PacsExamCatalog(find).find_prior_exams("CL0TEST")] == ["CL0OLD"]


def test_prior_exams_ask_the_pacs_twice_not_three_times():
    """The exam's own studies are asked once: for its date AND for the patient's name and birth date."""
    find = FakeFind([_study("CL0TEST", "20250612"), _study("CL0OLD", "20240108")])
    PacsExamCatalog(find).find_prior_exams("CL0TEST")
    assert find.asked == [("STUDY", "CL0TEST", None), ("STUDY", None, NAME)]


def test_two_studies_with_the_same_series_number_are_told_apart_by_their_uids():
    """Seen on the station: one Exam ID, two studies, a series 13 in each; only one is the T2."""
    answers = [_Answer(SeriesNumber=13, SeriesDescription="T2mapping CUISSES", SeriesInstanceUID="1.2.t2",
                       StudyInstanceUID="1.2.studyA", SeriesDate="20261203", SeriesTime="103200"),
               _Answer(SeriesNumber=13, SeriesDescription="localizer", SeriesInstanceUID="1.2.loc",
                       StudyInstanceUID="1.2.studyB", SeriesDate="20261203", SeriesTime="110500")]
    find = SimpleNamespace(search_data=lambda criteria: answers)

    series = PacsExamCatalog(find).show_series("CL0TEST")

    assert [(s.series_id, s.series_instance_uid, s.study_instance_uid, s.series_time) for s in series] == [
        ("13", "1.2.t2", "1.2.studyA", "103200"), ("13", "1.2.loc", "1.2.studyB", "110500")]


# --- find_exams: by the start of the exam ID, or by name + birth date (the exam's date narrows down)

PATIENT = [_study("CL2WH260618", "20260618"), _study("CL2WH250312", "20250312"),
           _study("CL2WH250312", "20250312", description="second study of the same exam")]
HOMONYM = _study("CL2WH240101", "20240101", birth="19900505")


def test_the_start_of_the_exam_id_finds_every_exam_that_begins_with_it():
    find = FakeFind(PATIENT + [_study("CL2OB260618", "20260618", name="OTHER^ONE")])

    exams = PacsExamCatalog(find).find_exams(exam_id_start="cl2wh")

    assert [e.exam_id for e in exams] == ["CL2WH260618", "CL2WH250312"]    # most recent first, one per exam
    assert find.asked[-1] == ("STUDY", "CL2WH*", None)


def test_too_short_a_start_is_refused_before_asking_the_pacs():
    find = FakeFind(PATIENT)

    with pytest.raises(ValueError):
        PacsExamCatalog(find).find_exams(exam_id_start="CL2")
    assert find.asked == []


def test_name_and_exam_date_find_the_exams_of_that_day_homonyms_included():
    find = FakeFind(PATIENT + [_study("CL2WH250312B", "20250312", birth="19900505")])

    exams = PacsExamCatalog(find).find_exams(patient_name="doe jane", exam_date="2025-03-12")

    assert [e.exam_id for e in exams] == ["CL2WH250312", "CL2WH250312B"]   # told apart by their birth date
    assert (exams[0].patient_name, exams[0].birth_date, exams[0].exam_date) == ("DOE JANE", "1980-01-01", "2025-03-12")
    assert find.asked[-1] == ("STUDY", None, "DOE*JANE*")
    assert find.dates[-1] == "20250312"


def test_the_birth_date_leaves_the_homonym_out():
    find = FakeFind(PATIENT + [HOMONYM, _study("CL2WH250312B", "20250312", birth="19900505")])

    exams = PacsExamCatalog(find).find_exams(patient_name="doe", exam_date="2025-03-12", birth_date="1980-01-01")

    assert [e.exam_id for e in exams] == ["CL2WH250312"]


@pytest.mark.parametrize("name, exam_date", [("", "2025-03-12"), ("   ", "2025-03-12"), ("doe", None), (None, None)])
def test_never_a_search_without_both_name_and_exam_date(name, exam_date):
    find = FakeFind(PATIENT)

    with pytest.raises(ValueError) as error:
        PacsExamCatalog(find).find_exams(patient_name=name, exam_date=exam_date, birth_date="1980-01-01")
    assert find.asked == []
    assert "DOE" not in str(error.value).upper()
