"""End-to-end: result JSON files -> medical report (HTML rendered into the PDF).

Input: tests/fixtures/report, built from a real run (CL2PA260910, legs and thighs, FF and T2),
anonymised (exam id E2E001, dates shifted) and lightened (1 Dixon slice out of 8). A synthetic
antecedent one year earlier (FF -8 points, T2 -3 ms) exercises the evolution display.
Note: the legs Dixon of this exam has a known right-side water/fat swap (FF ~96 %); the test checks
that the report shows exactly what the JSON contains, not that the value is clinically right (RES-001).

No section config is passed: the report uses medical_report's default config.json, like the GUI and `pipeline report`.
Values are checked in the HTML that weasyprint converts into the PDF (same name as the PDF, .html).
"""

import json
import re
from pathlib import Path

import pytest
import weasyprint

from adapters.report.medical_report_generator import MedicalReportGenerator
from adapters.pacs.patient_identity import PatientIdentityError
from medical_report.comment_generator import select_comment
from medical_report.section_generator import generate_pdf
from medical_report.section_generator.src.domain.report_muscles import EXCLUDED_MUSCLES, abbr, muscle_ids
from qc_helpers import store_with_validated

FIXTURES = Path(__file__).parent / "fixtures" / "report"
EXAM_ID, EXAM_DATE = "E2E001", "2020-01-01"
SECTIONS = [("FF", "legs", "dixon3pt"), ("T2", "legs", "t2map_3exp"),
            ("FF", "thighs", "dixon3pt"), ("T2", "thighs", "t2map_3exp")]
# muscles of the value tables = every muscle of the report list (src/domain/report_muscles.py)
TABLE_MUSCLES = {segment: muscle_ids(segment) for segment in ("legs", "thighs")}
SIDE_LABELS = {"L": "Gauche (G)", "R": "Droite (D)"}
BLOCKS = [(segment, method) for _, segment, method in SECTIONS]


def _all_checked():
    """Every block of E2E001 has a passing validated QC (the antecedent shares the exam id, so it passes too)."""
    return store_with_validated(EXAM_ID, BLOCKS)


def _exam(segment, method, date=EXAM_DATE):
    return json.loads((FIXTURES / f"{EXAM_ID}_{date}_{segment}_{method}_1.0_1.0.json").read_text(encoding="utf-8"))


def _text(html):
    html = re.sub(r'src="data:[^"]+"', "", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


IDENTITY = {"patient_name": "TEST PATIENT", "birth_date": "01/01/1970"}   # fake PACS answer


def _fake_pacs(exam_id, exam_date):
    assert (exam_id, exam_date) == (EXAM_ID, EXAM_DATE)
    return IDENTITY


def _pacs_unreachable(exam_id, exam_date):
    raise PatientIdentityError(f"No study found on the PACS for {exam_id} on {exam_date}")


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    out = tmp_path_factory.mktemp("report")
    store = _all_checked()
    pdf = MedicalReportGenerator(identity_provider=_fake_pacs, qc_store=store).generate(
        [EXAM_ID], FIXTURES, out, lang="fr")
    html = pdf.with_suffix(".html").read_text(encoding="utf-8")   # the HTML weasyprint read, next to the PDF
    return pdf, html


def _side_tables(html, side):
    """Text of every per-side value table ('Gauche (G)' / 'Droite (D)' header + table)."""
    label = re.escape(SIDE_LABELS[side])
    blocks = re.findall(rf"<h5[^>]*>\s*{label}\s*</h5>\s*<table.*?</table>", html, flags=re.S)
    return [_text(b) for b in blocks]


def _displayed(biomarker, value):
    return f"{value * 100:.1f}%" if biomarker == "FF" else f"{value:.1f} ms"


def test_pdf_is_produced(report):
    pdf, _ = report
    assert pdf.read_bytes()[:5] == b"%PDF-"
    assert pdf.stat().st_size > 100_000


def test_thighs_come_before_legs(report):
    """Page order comes from the default config.json: thighs first."""
    _, html = report
    assert html.index("Repères anatomiques, cuisses") < html.index("Repères anatomiques, jambes")


def test_exam_date_printed(report):
    year, month, day = EXAM_DATE.split("-")
    assert f"Date d'examen : {day}/{month}/{year}" in _text(report[1])


@pytest.mark.parametrize("biomarker, segment, method", SECTIONS)
@pytest.mark.parametrize("side", ["L", "R"])
def test_every_muscle_value_lands_on_the_right_muscle_and_side(report, biomarker, segment, method, side):
    """RES-004 (automated part): each value in the report tables is the JSON value of that muscle and side."""
    values = {m["name"]: m["volume"]["stats"][biomarker] for m in _exam(segment, method)["muscles"]
              if m["side"] == side and biomarker in m["volume"]["stats"]}
    expected = [f"{abbr(name)}: {_displayed(biomarker, values[name])}" for name in TABLE_MUSCLES[segment]
                if name in values]

    tables = _side_tables(report[1], side)
    assert any(all(e in t for e in expected) for t in tables), expected


def test_t2_comment_printed(report):
    for segment in ("legs", "thighs"):
        comment = select_comment(_exam(segment, "t2map_3exp")["muscles"], lang="fr")["comment"]
        assert comment and comment in _text(report[1]), segment


def test_evolution_against_antecedent_printed(report):
    """FF legs right side: +8 points vs the antecedent -> 'aggravé' arrow with the value."""
    current = {m["name"]: m["volume"]["stats"]["FF"] for m in _exam("legs", "dixon3pt")["muscles"] if m["side"] == "R"}
    before = {m["name"]: m["volume"]["stats"]["FF"] for m in _exam("legs", "dixon3pt", "2019-01-01")["muscles"]
              if m["side"] == "R"}
    pct = round((current["TA"] - before["TA"]) * 100)

    text = _text(report[1])
    assert f"TA: ↑ {pct} pt" in text                                      # FF evolution in percentage points
    assert "Évolution depuis l'examen du 01/01/2019 (1 an)" in text       # date of the antecedent and time elapsed


def test_patient_identity_printed_in_the_header(report):
    """FONC-005: name and birth date from the PACS in the report header (they are in no JSON)."""
    text = _text(report[1])

    assert f"Patient(e) : {IDENTITY['patient_name']}" in text
    assert f"Date de naissance : {IDENTITY['birth_date']}" in text


def test_report_produced_with_blank_identity_when_pacs_fails(tmp_path, capsys):
    """PACS unreachable or exam not found: the report is still produced, the identity fields are left blank
    to be filled in by hand, and the user is warned."""
    pdf = MedicalReportGenerator(identity_provider=_pacs_unreachable, qc_store=_all_checked()).generate(
        [EXAM_ID], FIXTURES, tmp_path, lang="fr")
    text = _text(pdf.with_suffix(".html").read_text(encoding="utf-8"))

    assert pdf.exists()
    assert "Patient(e) : Date de naissance : Adressé" in text
    assert "Fill in the name and birth date by hand" in capsys.readouterr().out


@pytest.mark.xfail(strict=True, reason="The exam identifier is not printed in the header (only name, birth date "
                                       "and exam date). To decide with the physicians.")
def test_exam_identifier_printed(report):
    assert EXAM_ID in _text(report[1])


def test_the_patient_is_named_at_the_top_of_every_page(report):
    """Doctors' request (2026-12): a page lost on its own still says which patient and which exam it belongs to.
    Full header on page 1, a light one (no street address) on the next ones."""
    css = Path(generate_pdf.__file__).parent / "styles" / "report_styles.css"
    pages = weasyprint.HTML(string=report[1], base_url=str(css.parent.parent)).render(stylesheets=[str(css)]).pages
    assert len(pages) > 1
    for number, page in enumerate(pages, start=1):
        top = " ".join(box.text for box in page._page_box.descendants()
                       if hasattr(box, "text") and box.position_y < (200 if number == 1 else 130))   # px
        for expected in (IDENTITY["patient_name"], IDENTITY["birth_date"], "01/01/2020", "Compte-rendu d'examen"):
            assert expected in top
        assert ("75013 Paris" in top) == (number == 1)


def test_slices_are_in_radiological_view(report):
    """Doctors' request (2026-12): the patient's right on the left. The outlines of the JSON already are (right side
    at small x), so they are drawn as they are, never mirrored, and the right side comes first."""
    html = report[1]
    assert "scale(-1" not in html
    assert re.findall(r"<h5[^>]*>\s*(.*?)\s*</h5>", html) == [SIDE_LABELS["R"], SIDE_LABELS["L"]] * len(SECTIONS)
    drawings = re.findall(r'>([DG])</span><br>\s*<svg[^>]*viewBox="([-\d.]+) ', html)
    assert [side for side, _ in drawings] == ["D", "G"] * (2 * len(SECTIONS))   # the values and their evolution
    for (_, right_x), (_, left_x) in zip(drawings[::2], drawings[1::2]):
        assert float(right_x) < float(left_x)


def test_every_segmented_thigh_muscle_has_a_value_in_the_tables(report):
    """No segmented muscle is lost: all of them in the tables, also those not drawn on the diagram
    (BF_SH, AL), under their abbreviation ("*" when absent from the slice shown). Except AB and POP, left out of
    the whole report at the doctors' request (2026-12)."""
    tables = " ".join(_side_tables(report[1], "L"))
    for m in (m for m in _exam("thighs", "dixon3pt")["muscles"] if m["side"] == "L"):
        if m["name"] in EXCLUDED_MUSCLES:
            assert f"{abbr(m['name'])}:" not in report[1], m["name"]
            continue
        assert f"{abbr(m['name'])}: {_displayed('FF', m['volume']['stats']['FF'])}" in tables, m["name"]


def test_height_and_weight_printed_in_the_header_when_known(tmp_path):
    """Lot 5: height and weight from the DICOM headers (result JSON metadata) under the birth date."""
    data = tmp_path / "data"
    data.mkdir()
    for f in FIXTURES.glob(f"{EXAM_ID}_{EXAM_DATE}_*.json"):
        exam = json.loads(f.read_text(encoding="utf-8"))
        exam["metadata"].update(patient_size=1.68, patient_weight=61.0)
        (data / f.name).write_text(json.dumps(exam), encoding="utf-8")

    pdf = MedicalReportGenerator(identity_provider=_fake_pacs, qc_store=_all_checked()).generate(
        [EXAM_ID], data, tmp_path / "out", lang="fr")
    text = _text(pdf.with_suffix(".html").read_text(encoding="utf-8"))

    assert "Taille : 1.68 m · Poids : 61 kg" in text


def test_no_height_or_weight_line_when_unknown(report):
    """The fixtures have no height nor weight: nothing printed (no empty "Taille :")."""
    assert "Taille :" not in _text(report[1]) and "Poids :" not in _text(report[1])


# --- doctor's notes in the report

def _notes(tmp_path, *blocks):
    """A note store holding, for each (segment, method, text, n_images), a note with n images."""
    from datetime import datetime
    from PIL import Image
    from adapters.storage.file_doctor_note_store import FileDoctorNoteStore
    from runner.domain.doctor_note import DoctorNote, NoteImage

    store = FileDoctorNoteStore(tmp_path / "notes")
    for segment, method, text, n_images in blocks:
        names = []
        for i in range(n_images):
            picture = tmp_path / f"{segment}{method}{i}.png"
            Image.new("RGB", (30, 20), (10 * i, 80, 160)).save(picture)
            names.append(store.add_image(EXAM_ID, segment, method, str(picture)))
        store.save(DoctorNote(EXAM_ID, segment, method, text, tuple(NoteImage(n, f"Légende {n}") for n in names),
                              None, "dr", datetime(2026, 12, 9)))
    return store


def _report_with_notes(tmp_path, notes, blocks=BLOCKS):
    out = tmp_path / "out"
    pdf = MedicalReportGenerator(identity_provider=_fake_pacs, qc_store=store_with_validated(EXAM_ID, blocks),
                                 note_store=notes).generate([EXAM_ID], FIXTURES, out, lang="fr")
    return pdf.with_suffix(".html").read_text(encoding="utf-8")


def test_a_note_appears_under_its_section_with_its_images(tmp_path):
    html = _report_with_notes(tmp_path, _notes(tmp_path, ("thighs", "dixon3pt", "NOTE CUISSES FF < 5 %", 2)))
    text = _text(html)

    assert "Commentaire additionnel du médecin" in text
    assert "NOTE CUISSES FF &lt; 5 %" in html                                  # as written, escaped
    assert html.count('class="doctor-note"') == 1
    assert len(re.findall(r'<img src="data:image/png;base64,', html.split('class="doctor-note"')[1])) >= 2
    assert "Légende 1.png" in text and "Légende 2.png" in text
    # under the thighs FF section: after its title, before the thighs T2 one
    position = html.index('class="doctor-note"')
    assert html.index("Fraction de graisse (FF), cuisses") < position < html.index("T2 de l'eau musculaire, cuisses")


def test_a_note_of_a_block_removed_by_the_qc_appears_under_no_result(tmp_path):
    kept = [b for b in BLOCKS if b != ("thighs", "t2map_3exp")]
    html = _report_with_notes(tmp_path, _notes(tmp_path, ("thighs", "t2map_3exp", "NOTE CUISSES T2", 0)), kept)

    after = html[html.index("NOTE CUISSES T2") - 3000:html.index("NOTE CUISSES T2")]
    assert "Pas de résultat pour cet examen." in _text(after)


def test_a_note_of_a_segment_with_no_section_still_appears(tmp_path):
    thighs_only = [b for b in BLOCKS if b[0] == "thighs"]
    html = _report_with_notes(tmp_path, _notes(tmp_path, ("legs", "dixon3pt", "NOTE JAMBES FF", 1)), thighs_only)
    text = _text(html)

    assert "NOTE JAMBES FF" in text
    assert text.index("Fraction de graisse (FF), jambes") < text.index("NOTE JAMBES FF")
    assert "Pas de résultat pour cet examen." in text


def test_no_note_no_block(tmp_path):
    assert 'class="doctor-note"' not in _report_with_notes(tmp_path, _notes(tmp_path))


def test_a_note_names_its_section_in_case_it_falls_on_the_next_page(tmp_path):
    text = _text(_report_with_notes(tmp_path, _notes(tmp_path, ("thighs", "dixon3pt", "NOTE", 0))))
    assert "Commentaire additionnel du médecin · Fraction de graisse (FF), cuisses" in text
