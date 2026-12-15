"""
gui/session.py
Orchestrates running sections' pipelines and generating the report.
"""

import threading

import numba

from adapters.fakes.dummy_exam_catalog import DummyExamCatalog
from adapters.report.medical_report_generator import MedicalReportGenerator
from runner import progress
from runner.domain.errors import PipelineError
from runner.application.job_runner import RESULT_DIR
from runner.application.pipeline import run_pipeline
from adapters.storage.file_job_store import FileJobStore
from adapters.images.image_sources import image_source_for
from adapters.storage.file_prior_exam_store import FilePriorExamStore
from adapters.storage.file_report_choice_store import FileReportChoiceStore
from adapters.storage.file_qc_review_store import FileQCReviewStore
from runner.application.prior_exam_checking import blocks_to_compute, report_exam_ids


class ReportSession:
    def __init__(self, on_progress, on_section_status, on_done, on_report_done):
        self.on_progress = on_progress
        self.on_section_status = on_section_status
        self.on_done = on_done
        self.on_report_done = on_report_done
        self._current_section_label = ""
        self.prior_store = FilePriorExamStore()     # the prior exam chosen for each exam
        progress.set_listener(self._on_announce)

    def _on_announce(self, text, level):
        """progress.announce() listener: prefix pipeline step names with the current section."""
        prefix = f"{self._current_section_label} - " if self._current_section_label else ""
        self.on_progress(prefix + text)

    def validate_all(self, sections):
        """Validate every section before running anything. Return an error string, or None."""
        for section in sections:
            error = section.validate()
            if error:
                return f"{section.display_name()}: {error}"
        return None

    def shared_exam_id(self, sections):
        """Return the exam_id shared by every section, or None if they differ or are empty."""
        exam_ids = {section.exam_id() for section in sections}
        if len(exam_ids) == 1 and next(iter(exam_ids)):
            return next(iter(exam_ids))
        return None

    def run_all(self, sections):
        """Kick off _run_all_sync in a background thread."""
        threading.Thread(target=self._run_all_sync, args=(sections,), daemon=True).start()

    def _run_all_sync(self, sections):
        total = len(sections)
        for i, section in enumerate(sections, start=1):
            self._current_section_label = f"Section {i}/{total} ({section.display_name()})"
            self.on_section_status(section, "running")
            try:
                kwargs = section.to_kwargs()
                result = run_pipeline(catalog=DummyExamCatalog(), image_source_for=image_source_for,
                                      job_store=FileJobStore(), **kwargs)
            except PipelineError as exc:
                self.on_section_status(section, "error")
                self._current_section_label = ""
                self.on_done(str(exc))
                return
            except Exception as exc:
                self.on_section_status(section, "error")
                self._current_section_label = ""
                self.on_done(f"{type(exc).__name__}: {exc}")
                raise

            # TO DO: "suspended" (QC checkpoint) gets the "error" color for now — it isn't a
            # failure, but there's no GUI resume flow yet, so it needs attention just like one.
            if result.status == "suspended":
                self.on_section_status(section, "error")
            else:
                self.on_section_status(section, "done")

        # the prior exam chosen for this exam (door 1): its blocks without results are computed in the same Run
        exam_id = self.shared_exam_id(sections)
        error = self._compute_prior_exam(exam_id, [section.to_kwargs() for section in sections]) if exam_id else None
        self._current_section_label = ""
        self.on_done(error)

    def run_prior_exam(self, exam_id, output_dir):
        """Door 2: compute, in a background thread, the blocks of the prior exam chosen for exam_id that have no
        results yet; their QC images go to output_dir. on_done(error or None) as for a Run."""
        def compute():
            error = self._compute_prior_exam(exam_id, [{"output_dir": output_dir, "qc": "global"}])
            self._current_section_label = ""
            self.on_done(error)
        threading.Thread(target=compute, daemon=True).start()

    def _compute_prior_exam(self, exam_id, settings):
        """Compute the blocks of the prior exam chosen for exam_id still without results (none if no prior exam is
        chosen, or if they are all computed). Images come from the PACS, series as confirmed in the choice.
        settings: kwargs of the current exam's sections; each prior block takes the output folder, QC mode and
        method parameters of the section of the same block (else of the first one). Returns an error or None."""
        choice = self.prior_store.load(exam_id)
        if choice is None:
            return None
        for segment, method, series in blocks_to_compute(choice, FileQCReviewStore()):
            base = _settings_for(settings, segment, method)
            self._current_section_label = f"Antérieur {choice.prior_date} ({method}, {segment})"
            try:
                run_pipeline(catalog=DummyExamCatalog(), image_source_for=image_source_for, job_store=FileJobStore(),
                             source_dir=None, acquisition_id={"1.0": {segment: None}},
                             method=(method, base.get("method", (method, {}))[1]),
                             output_dir=base["output_dir"], series=list(series.series), qc=base.get("qc", "global"),
                             exam_id=choice.prior_id, seg_series=list(series.seg_series) or None)
            except PipelineError as exc:
                return f"Antérieur {choice.prior_id}, {segment} {method} : {exc}"
            except Exception as exc:
                return f"Antérieur {choice.prior_id}, {segment} {method} : {type(exc).__name__}: {exc}"
        return None

    def generate_report(self, exam_id, report_dir, lang="fr"):
        """Kick off _generate_report_sync in a background thread. lang: "fr" or "en"."""
        threading.Thread(target=self._generate_report_sync, args=(exam_id, report_dir, lang), daemon=True).start()

    def _generate_report_sync(self, exam_id, report_dir, lang="fr"):
        # the report's blocks come from the files only (results + their QC), like `pipeline report`
        # The report smooths thousands of muscle outlines, each a tiny numba call spread over every core: on the
        # shared station, busy, each call waits for its slowest core (4 min instead of 1). One core, for this
        # thread only (set_num_threads is per thread): the Runs keep all the cores.
        numba.set_num_threads(1)
        try:
            choice = FileReportChoiceStore().load(exam_id)      # what the user left out (report window)
            pdf_path = MedicalReportGenerator().generate(
                report_exam_ids(exam_id, self.prior_store), RESULT_DIR, report_dir, lang=lang, config=None,
                left_out_blocks=choice.left_out_blocks if choice else (),
                left_out_notes=choice.left_out_notes if choice else (),
            )
        except Exception as exc:
            self.on_report_done(f"{type(exc).__name__}: {exc}", None)
            raise
        self.on_report_done(None, pdf_path)


def _settings_for(settings, segment, method):
    """The section settings to reuse for a block of the prior exam: the section of the same segment and method,
    else the first section."""
    for kwargs in settings:
        segments = next(iter((kwargs.get("acquisition_id") or {None: {}}).values()))
        if kwargs.get("method", ("",))[0] == method and segment in segments:
            return kwargs
    return settings[0]
