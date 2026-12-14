from dataclasses import dataclass
from pathlib import Path
from typing import Literal


from runner.application import messages
from runner.ports.exam_catalog import AmbiguousExamError, NoExamForPatientError
from runner.domain.job import Job, JobState
from runner.application.job_runner import RESULT_DIR, run_job
from runner.domain.method import QCUserDecisions

@dataclass
class PipelineOutcome:
    """Result of run_pipeline.

    status "done"      -> job done, result file created.
    status "suspended" -> job_id and checkpoint are set; the job waits for QC.
    """
    exam_id: str
    status: Literal["done", "suspended"]
    pdf_path: Path | None = None
    job_id: str | None = None
    checkpoint: str | None = None
    qc_dir: Path | None = None


def run_pipeline(catalog, image_source_for, job_store, source_dir, acquisition_id, method,
        output_dir, series, qc, exam_id=None, patient_name=None, exam_date=None,
        debug=False, qc_dir=None, action=None, multicenter=False, seg_series=None,
        ext_seg=None, series_uids=None
        ):
    if not exam_id :
        exams = catalog.find_exams(patient_name)
        matches = [e for e in exams if e.exam_date == exam_date]
        if len(matches) == 0:
            msg, hint = messages.no_exam_for_patient(patient_name, exam_date)
            raise NoExamForPatientError(msg, hint=hint)
        if len(matches) > 1:
            msg, hint = messages.ambiguous_exam(patient_name, exam_date, [e.exam_id for e in matches])
            raise AmbiguousExamError(msg, hint=hint)
        exam_id = matches[0].exam_id

    acquisition, seg_dict = next(iter(acquisition_id.items()))
    segment_name, side = next(iter(seg_dict.items()))
    method_name, method_params = method
    if qc_dir:
        qc_dir = Path(qc_dir)
        qc_dir.mkdir(parents=True, exist_ok=True)
    job = Job(source_dir=source_dir, exam_id=exam_id, segment=segment_name,
              method_name=method_name, series=series, method_params=method_params,
              exam_date=exam_date, qc = qc, qc_dir = qc_dir, multicenter = multicenter, 
              seg_series=seg_series, ext_seg=ext_seg, series_uids=series_uids)
    run_job(job=job, output_dir=output_dir, image_source_for=image_source_for, job_store=job_store, debug=debug, decision=None, action=action)
    if job.state == JobState.SUSPENDED:
        return PipelineOutcome(
            exam_id=exam_id,
            status="suspended",
            job_id=job.job_id,
            checkpoint=job.checkpoint,
            qc_dir=job.qc_dir
        )
    # exam_ids_for_report = [exam_id]
    # if with_antecedent :
    #     related = catalog.find_related_exams(exam_id)
    #     if len(related) == 0 :
    #         raise ValueError(f"No prior exam of {exam_id}")
    #     most_recent = max(related, key=lambda e: e.exam_date)
                            
    #     exam_ids_for_report.append(most_recent.exam_id)
    # pdf_path = report_generator.generate(exam_ids_for_report, RESULT_DIR, output_dir, lang=lang)
    return PipelineOutcome(
        exam_id=exam_id,
        status="done",
        pdf_path=None,
        job_id=job.job_id,
    )

