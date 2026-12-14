from dataclasses import replace
from pathlib import Path

from runner.application.job_runner import run_job
from runner.domain.job import JobState


def redo_from_qc(job_id, action, image_source_for, job_store, output_dir=None, debug=False):
    """After the final QC of a finished run: compute the block again with a correction (a swap seen in the QC).

    Not resume_pipeline: resume goes on with a run paused at a QC checkpoint; here the run is finished.
    The finished job is copied into a new run (new job_id, new folders): same exam, series, UIDs and source,
    nothing to type again. The earlier run and its results are left as they were.
    The new run writes the results copy read by the report: the report and the QC window follow it.

    output_dir: where the QC images go; not given, the folder of the earlier run's QC images.
    """
    done = job_store.load(job_id)
    if output_dir is None:
        if not done.qc_dir:
            raise ValueError(f"run {job_id} has no QC folder: give output_dir")
        output_dir = Path(done.qc_dir).parent        # qc_dir = output_dir / job_id (make_qc_dir)
    # "global": QC images for the QC of the new run, and no pause at a checkpoint
    job = replace(done, job_id=None, checkpoint=None, workdir=None, qc_dir=None, qc="global", state=JobState.PENDING)
    return run_job(job, output_dir, image_source_for, job_store, debug=debug, action=action)
