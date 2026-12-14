"""report_file_name: year_examID_NO_Pr.pdf, _2 if taken, no initials without a name, no accents."""

from runner.domain.report_name import report_file_name


def test_year_exam_and_initials():
    assert report_file_name("CL2KZ260107", "2025-01-07", "DUPONT", "BAPTISTE", []) == "2025_CL2KZ260107_DU_Ba.pdf"


def test_accents_are_dropped():
    assert report_file_name("CL1", "2026-12-14", "Écrin", "émilie", []) == "2026_CL1_EC_Em.pdf"


def test_without_a_name_no_initials():
    assert report_file_name("CL1", "2026-12-14", None, None, []) == "2026_CL1.pdf"


def test_a_name_taken_gets_a_number():
    taken = ["2026_CL1_DU_Ba.pdf", "2026_CL1_DU_Ba_2.pdf"]
    assert report_file_name("CL1", "2026-12-14", "Dupont", "Baptiste", taken) == "2026_CL1_DU_Ba_3.pdf"
