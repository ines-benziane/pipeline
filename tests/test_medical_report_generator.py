from types import SimpleNamespace

import pytest

from adapters.report import medical_report_generator as mrg
from adapters.report.medical_report_generator import MedicalReportGenerator
from qc_helpers import store_with_validated, validated_qc
from runner.domain.qc_review import MapDecision, SegmentationDecision
from runner.ports.report_generator import NoPDFGeneratedError, NoSectionAfterQCError


def _exam(exam_id, segment, method, date="2026-01-12", job_id="default"):
    """Results of one block; by default produced by the run "<exam_id>-job", the one validated_qc checks."""
    job_id = f"{exam_id}-job" if job_id == "default" else job_id
    return SimpleNamespace(metadata=SimpleNamespace(exam_id=exam_id, segment=segment, method=method,
                                                    exam_date=date, job_id=job_id))


def _section(segment, method, antecedents=(), job_id="default"):
    """What get_exam returns for one section: the exam of the section and its antecedents."""
    return SimpleNamespace(section_name=f"{segment}_{method}", exam=_exam("exam_test", segment, method, job_id=job_id),
                           antecedents=list(antecedents))


def _fake_get_exam(exam_id, data_dir, config_data=None, antecedent_ids=()):
    """Fake hermétique : renvoie un résultat non vide sans toucher au disque,
    pour atteindre l'appel à create_pdf (seul point réellement testé ici)."""
    return [_section("thighs", "dixon3pt")]


def _no_pacs(exam_id, exam_date):
    """Fake identity provider: these tests do not query the PACS."""
    return {"patient_name": "TEST PATIENT", "birth_date": "01/01/1970"}


def _fake_create_pdf_writes_nothing(*args, **kwargs):
    """Fake create_pdf qui n'écrit rien — simule un échec interne avalé."""
    return None


def _checked(tmp_path):
    return store_with_validated("exam_test", [("thighs", "dixon3pt")])


def test_generate_raises_when_create_pdf_writes_nothing(tmp_path, monkeypatch):
    output_dir = tmp_path / "out"
    monkeypatch.setattr(mrg, "get_exam", _fake_get_exam)
    monkeypatch.setattr(mrg, "create_pdf", _fake_create_pdf_writes_nothing)

    generator = MedicalReportGenerator(identity_provider=_no_pacs, qc_store=_checked(tmp_path))
    with pytest.raises(NoPDFGeneratedError):
        generator.generate(["exam_test"], tmp_path / "data", output_dir)


def test_earlier_report_is_kept_and_never_returned(tmp_path, monkeypatch):
    """The new report gets a new name (_2): an earlier one is neither overwritten nor taken for the new one."""
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    earlier = output_dir / "2026_exam_test.pdf"
    earlier.write_bytes(b"earlier report")

    monkeypatch.setattr(mrg, "get_exam", _fake_get_exam)
    monkeypatch.setattr(mrg, "create_pdf", _fake_create_pdf_writes_nothing)

    generator = MedicalReportGenerator(identity_provider=_no_pacs, qc_store=_checked(tmp_path))
    with pytest.raises(NoPDFGeneratedError):
        generator.generate(["exam_test"], tmp_path / "data", output_dir)

    assert earlier.read_bytes() == b"earlier report"


# --- QC filter: a section appears only if the latest validated QC of its block lets it appear


@pytest.fixture
def pdf_input(monkeypatch):
    """Replace create_pdf: record the sections it receives and write an empty PDF."""
    received = {}

    def fake_create_pdf(exams, output_dir, output_name, **kwargs):
        received["sections"] = exams
        (output_dir / output_name).write_bytes(b"%PDF-")

    monkeypatch.setattr(mrg, "create_pdf", fake_create_pdf)
    return received


def _generate(tmp_path, monkeypatch, sections, store):
    monkeypatch.setattr(mrg, "get_exam", lambda *args, **kwargs: sections)
    MedicalReportGenerator(identity_provider=_no_pacs, qc_store=store).generate(
        ["exam_test"], tmp_path / "data", tmp_path / "out")


def test_section_without_validated_qc_is_removed_and_reported(tmp_path, monkeypatch, pdf_input, capsys):
    sections = [_section("thighs", "dixon3pt"), _section("thighs", "t2map_3exp")]
    _generate(tmp_path, monkeypatch, sections, _checked(tmp_path))

    assert [s.section_name for s in pdf_input["sections"]] == ["thighs_dixon3pt"]
    assert "thighs_t2map_3exp" in capsys.readouterr().out


@pytest.mark.parametrize("map_decision, seg_decision", [
    (MapDecision.REJECTED, SegmentationDecision.ACCEPTED),
    (MapDecision.COMPLETE, SegmentationDecision.REJECTED),
    (MapDecision.LEFT_ONLY, SegmentationDecision.ACCEPTED),   # one side: whole section removed for now
])
def test_section_not_fully_accepted_is_removed(tmp_path, monkeypatch, pdf_input, map_decision, seg_decision):
    store = _checked(tmp_path)
    store.save(validated_qc("exam_test", "legs", "dixon3pt", map_decision=map_decision, map_reason="r",
                            seg_decision=seg_decision, seg_reason="r"))
    _generate(tmp_path, monkeypatch, [_section("thighs", "dixon3pt"), _section("legs", "dixon3pt")], store)

    assert [s.section_name for s in pdf_input["sections"]] == ["thighs_dixon3pt"]


def test_no_report_when_no_section_passes_the_qc(tmp_path, monkeypatch, pdf_input):
    with pytest.raises(NoSectionAfterQCError):
        _generate(tmp_path, monkeypatch, [_section("thighs", "dixon3pt")], store_with_validated("x", []))

    assert "sections" not in pdf_input   # create_pdf never called


def test_qc_of_an_earlier_run_does_not_cover_rerun_results(tmp_path, monkeypatch, pdf_input):
    """The block was checked, then run again: the results in the pool are the new run's, nobody checked them."""
    sections = [_section("thighs", "dixon3pt"), _section("legs", "dixon3pt", job_id="exam_test-rerun")]
    store = _checked(tmp_path)
    store.save(validated_qc("exam_test", "legs", "dixon3pt"))   # checks "exam_test-job", the earlier run

    _generate(tmp_path, monkeypatch, sections, store)

    assert [s.section_name for s in pdf_input["sections"]] == ["thighs_dixon3pt"]


def test_results_written_before_job_id_existed_are_removed(tmp_path, monkeypatch, pdf_input):
    """No job_id in the results: nothing proves a QC was made on them."""
    sections = [_section("thighs", "dixon3pt"), _section("legs", "dixon3pt", job_id=None)]
    store = _checked(tmp_path)
    store.save(validated_qc("exam_test", "legs", "dixon3pt"))

    _generate(tmp_path, monkeypatch, sections, store)

    assert [s.section_name for s in pdf_input["sections"]] == ["thighs_dixon3pt"]


def test_antecedent_without_validated_qc_is_left_out_of_the_comparison(tmp_path, monkeypatch, pdf_input):
    checked_ant = _exam("ant_ok", "thighs", "dixon3pt", date="2025-01-12")
    unchecked_ant = _exam("ant_nope", "thighs", "dixon3pt", date="2024-01-12")
    store = _checked(tmp_path)
    store.save(validated_qc("ant_ok", "thighs", "dixon3pt"))

    _generate(tmp_path, monkeypatch, [_section("thighs", "dixon3pt", [unchecked_ant, checked_ant])], store)

    assert pdf_input["sections"][0].antecedents == [checked_ant]


# --- doctor's notes

def _note_store_with(tmp_path, segment, method, text, n_images=0):
    from datetime import datetime
    from PIL import Image
    from adapters.storage.file_doctor_note_store import FileDoctorNoteStore
    from runner.domain.doctor_note import DoctorNote, NoteImage

    store = FileDoctorNoteStore(tmp_path / "notes")
    names = []
    for i in range(n_images):
        picture = tmp_path / f"p{i}.png"
        Image.new("RGB", (20, 10)).save(picture)
        names.append(store.add_image("E2E001", segment, method, str(picture)))
    store.save(DoctorNote("E2E001", segment, method, text, tuple(NoteImage(n, f"cap {n}") for n in names),
                          None, "dr", datetime(2026, 12, 9)))
    return store


def test_doctor_notes_are_keyed_by_segment_and_biomarker_with_encoded_images(tmp_path):
    store = _note_store_with(tmp_path, "legs", "t2map_3exp", "Note jambes T2.", n_images=2)

    notes = mrg.MedicalReportGenerator()._doctor_notes(store, "E2E001")

    assert list(notes) == ["legs/T2"]
    assert notes["legs/T2"]["text"] == "Note jambes T2."
    assert [i["caption"] for i in notes["legs/T2"]["images"]] == ["cap 1.png", "cap 2.png"]
    assert all(i["src"].startswith("data:image/png;base64,") for i in notes["legs/T2"]["images"])


def test_no_note_no_entry(tmp_path):
    from adapters.storage.file_doctor_note_store import FileDoctorNoteStore
    assert mrg.MedicalReportGenerator()._doctor_notes(FileDoctorNoteStore(tmp_path), "E2E001") == {}


# --- report choice: blocks and notes the user left out of this report

def test_a_block_left_out_by_the_user_is_not_in_the_report(tmp_path, monkeypatch, pdf_input):
    monkeypatch.setattr(mrg, "get_exam", lambda *args, **kwargs: [_section("thighs", "dixon3pt"),
                                                                  _section("legs", "dixon3pt")])
    store = store_with_validated("exam_test", [("thighs", "dixon3pt"), ("legs", "dixon3pt")])
    MedicalReportGenerator(identity_provider=_no_pacs, qc_store=store).generate(
        ["exam_test"], tmp_path / "data", tmp_path / "out", left_out_blocks=[("legs", "dixon3pt")])

    assert [s.section_name for s in pdf_input["sections"]] == ["thighs_dixon3pt"]


def test_left_out_blocks_and_notes_reach_create_pdf(tmp_path, monkeypatch):
    received = {}

    def fake_create_pdf(exams, output_dir, output_name, **kwargs):
        received.update(kwargs)
        (output_dir / output_name).write_bytes(b"%PDF-")

    monkeypatch.setattr(mrg, "create_pdf", fake_create_pdf)
    monkeypatch.setattr(mrg, "get_exam", lambda *args, **kwargs: [_section("thighs", "dixon3pt")])
    notes = _note_store_with(tmp_path, "thighs", "dixon3pt", "Note cuisses FF.")
    MedicalReportGenerator(identity_provider=_no_pacs, qc_store=_checked(tmp_path), note_store=notes).generate(
        ["E2E001"], tmp_path / "data", tmp_path / "out", left_out_blocks=[("legs", "t2map_3exp")],
        left_out_notes=[("thighs", "dixon3pt")])

    assert received["left_out"] == ["legs/T2"]
    assert received["doctor_notes"] == {}
