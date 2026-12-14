"""Run job, manage its state. 
If SUCCESS : save the final result file (JSON file used by medical_report).
If any exception raised : job's state becomes FAILED --Later : and the crash mode is activated. 
"""

import logging
import json
from pathlib import Path

from mutools.io import volume
from mutools import io

from runner.domain.method import Result, QCCheckpoint, RunContext
from runner import methods_registry
from runner.domain.job import JobState
from runner.progress import announce

WORKDIR_ROOT = Path(__file__).resolve().parents[2] / "workdirs"   # runner/application/ -> repo root
RESULT_DIR = WORKDIR_ROOT / "results"

log = logging.getLogger(__name__)

def make_workdir(job_id: str) -> Path:
    workdir = WORKDIR_ROOT / job_id
    workdir.mkdir(parents=True, exist_ok=True)
    return workdir 

def make_qc_dir(output_dir, job_id: str) -> Path:
    qc_dir = Path(output_dir) / job_id
    qc_dir.mkdir(parents=True, exist_ok=True)
    return qc_dir

def run_job(job, output_dir, image_source_for, job_store, debug=False, decision=None, action=None) :
    """image_source_for(source_dir) -> ImageSource: where the images of the job come from (chosen outside the
    runner, see adapters/images/image_sources.py). Asked again at every run, so a correction gets the images anew.
    job_store: where the job and its state are kept (port JobStore)."""
    if action and decision is not None:
        decision.decision_status="pending"
    method = methods_registry.get(job.method_name)
    job.workdir = make_workdir(job.job_id)
    job.state = JobState.IN_PROGRESS
    log_path = job.workdir / "run.log"
    handler = logging.FileHandler(log_path)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.setLevel(logging.DEBUG if debug else logging.INFO)
    root_logger = logging.getLogger()
    previous_level = root_logger.level
    root_logger.setLevel(logging.DEBUG if debug else logging.INFO)
    root_logger.addHandler(handler)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("docker").setLevel(logging.WARNING)

    job_store.save(job)
    announce(f"Task {job.job_id} started - {job.method_name} / {job.segment}")
    if job.qc_dir is None:
        job.qc_dir = make_qc_dir(output_dir, job.job_id)
    try:
        if job.checkpoint:
            result = method.handle_checkpoint(name=job.checkpoint, workdir=job.workdir, segment=job.segment,
                                              exam_id=job.exam_id, qc=job.qc, qc_dir=job.qc_dir, decision=decision,
                                              debug=debug, multicenter=job.multicenter, seg_series=job.seg_series)
        else:
            images = image_source_for(job.source_dir).load(job.exam_id, list(job.series) + list(job.seg_series or []),
                                                           series_uids=job.series_uids)
            ctx = RunContext(images=images, exam_id=job.exam_id, workdir=job.workdir,
                             segment=job.segment, series=job.series, qc=job.qc, params=job.method_params,
                             exam_date=job.exam_date, qc_dir=job.qc_dir, decision=decision, debug=debug,
                             action=action, multicenter=job.multicenter, seg_series=job.seg_series, ext_seg=job.ext_seg)
            result = method.run(ctx)

    except QCCheckpoint as e:
        log.info("job %s suspended for QC (%s)", job.job_id, e)
        announce(f"Task {job.job_id} paused for QC (checkpoint: {e.name})")
        job.state = JobState.SUSPENDED
        job.checkpoint = e.name
        job_store.save(job)
        return(job)

    except Exception:
        log.exception("job %s failed", job.job_id)          # the error and its traceback in run.log
        announce(f"Task {job.job_id} failed")
        job.state = JobState.FAILED
        job_store.save(job)
        raise
    finally :
        root_logger.removeHandler(handler)
        root_logger.setLevel(previous_level)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    run_results = result.results                            # original, kept in the run folder
    current_results = RESULT_DIR / run_results.name         # current version of the block, read by the report
    text = run_results.read_text(encoding="utf-8")
    data = json.loads(text)
    data["metadata"]["job_id"] = job.job_id
    text = json.dumps(data, indent=2, ensure_ascii=False)
    run_results.write_text(text, encoding="utf-8")
    current_results.write_text(text, encoding="utf-8")

    if result.auto_valid: #not implemented yet, auto-valid=yes
        job.state = JobState.RESULTS_READY
    else :
        job.state = JobState.SUSPENDED
    job_store.save(job)
    announce(f"Task {job.job_id} done - {result.results.name}")
    return job
