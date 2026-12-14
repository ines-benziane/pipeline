import base64
from pathlib import Path

from medical_report.interface.orchestrator import get_exam
from medical_report.section_generator.generate_pdf import create_pdf
from adapters.pacs.patient_identity import PatientIdentityError, fetch_identity
from runner.domain.blocks import BIOMARKERS, BLOCKS
from runner.domain.qc_review import SectionFate, latest_validated, section_plan
from runner.domain.report_name import report_file_name

from runner.ports.report_generator import NoPDFGeneratedError, NoResultsFoundError, NoSectionAfterQCError, ReportGenerator
from adapters.storage.file_qc_review_store import FileQCReviewStore
from adapters.storage.file_doctor_note_store import FileDoctorNoteStore


class MedicalReportGenerator(ReportGenerator):
    def __init__(self, identity_provider=fetch_identity, qc_store=None, note_store=None):
        self.identity_provider = identity_provider
        self.qc_store = qc_store   # None: the QCs are read in the results JSON of data_dir (see generate)
        self.note_store = note_store

    def generate(self, exam_ids, data_dir, output_dir, *, lang="en", config=None,
                 left_out_blocks=(), left_out_notes=()) -> Path:
        data_dir = Path(data_dir)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        antecedent_ids = exam_ids[1:]
        exams = get_exam(exam_ids[0], data_dir, config_data=config, antecedent_ids=antecedent_ids)
        if not exams:
            raise NoResultsFoundError(exam_ids[0], data_dir)
        qc_store = self.qc_store if self.qc_store is not None else FileQCReviewStore(result_dir=data_dir)
        note_store = self.note_store if self.note_store is not None else FileDoctorNoteStore()
        exams, removed = self._apply_qc(exams, qc_store)
        if removed:
            print(f"Warning: sections removed by the QC (not checked or rejected): {', '.join(removed)}")
        left_out = set(map(tuple, left_out_blocks))
        exams = [s for s in exams if (s.exam.metadata.segment, s.exam.metadata.method) not in left_out]
        if not exams:
            raise NoSectionAfterQCError(exam_ids[0], removed)
        exam_date = exams[0].exam.metadata.exam_date
        try :
            identity = self.identity_provider(exam_ids[0], exam_date)
        except PatientIdentityError as error :
            identity = None
            print(f"Warning: patient identity not found ({error}). Fill in the name and birth date by hand in the report.")
        # "2025_CL2KZ260107_DU_Ba.pdf": a new name each time (_2, _3...), an earlier report is never overwritten
        output_name = report_file_name(exam_ids[0], exam_date, (identity or {}).get("last_name"),
                                       (identity or {}).get("first_name"), [p.name for p in output_dir.iterdir()])
        pdf_path = output_dir / output_name
        notes_out = left_out | set(map(tuple, left_out_notes))
        create_pdf(exams, output_dir=output_dir, output_name=output_name, lang=lang, patient_identity=identity,
                   doctor_notes=self._doctor_notes(note_store, exam_ids[0], skip=notes_out),
                   left_out=[f"{segment}/{BIOMARKERS[method]}" for segment, method in sorted(left_out)])
        if not pdf_path.exists():
            raise NoPDFGeneratedError(exam_ids[0], pdf_path)

        return pdf_path

    def _qc_allows(self, qc_store, exam_id, segment, method, job_id) -> bool:
        """True if the QC that counts for this block lets its section appear in the report.
        Only the QCs of the run that produced these results (same job_id) count."""
        qcs = qc_store.list_for_block(exam_id, segment, method)
        qcs = [qc for qc in qcs if qc.job_id == job_id]
        plan = section_plan(latest_validated(qcs))
        return plan.fate is SectionFate.SHOWN
    
    def _apply_qc(self, sections, qc_store):
        """Keep the sections whose QC lets them appear, and in each one the antecedents whose QC lets them appear.
        Returns the kept sections and the names of the removed ones."""
        kept = []
        removed = []
        for section in sections:
            meta = section.exam.metadata
            if not self._qc_allows(qc_store, meta.exam_id, meta.segment, meta.method, meta.job_id):
                removed.append(section.section_name)
                continue
            antecedents = []
            for antecedent in section.antecedents:
                ant_meta = antecedent.metadata
                if self._qc_allows(qc_store, ant_meta.exam_id, ant_meta.segment, ant_meta.method, ant_meta.job_id):
                    antecedents.append(antecedent)
            section.antecedents = antecedents
            kept.append(section)
        return kept, removed

    def _doctor_notes(self, note_store, exam_id, skip=()):
        """The doctor's notes of the exam, ready for the report: {"<segment>/<biomarker>": {"text", "images"}}.
        Every block counts, even one removed by the QC: the report then prints the note under 'no result'."""
        notes = {}
        for segment, method in BLOCKS:
            if (segment, method) in skip:
                continue                # left out of this report by the user
            biomarker = BIOMARKERS[method]
            note = note_store.load_note(exam_id, segment, method)
            if note is None:
                continue
            notes[f"{segment}/{biomarker}"] = {
                "text": note.text,
                "images": [{"src": _data_uri(note_store.image_path(note, image)), "caption": image.caption}
                           for image in note.images],
            }
        return notes


def _data_uri(path):
    """The image file as a data URI: the PDF carries it, nothing to fetch outside."""
    return "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode()

     # Un fichier du même nom peut déjà traîner dans output_dir (run précédent). On le
# supprime avant l'appel pour que "pdf_path.exists()" ci-dessous signifie bien
# "produit par cet appel", pas "un vieux fichier était déjà là".
# create_pdf avale ses propres exceptions (try/except interne qui imprime sur stdout
# sans relever) : si la génération échoue en interne, le NoPDFGeneratedError ci-dessous se
# déclenche bien, mais sans __cause__ vers l'erreur réelle — elle n'existe que dans
# la trace imprimée par create_pdf, perdue pour l'appelant.