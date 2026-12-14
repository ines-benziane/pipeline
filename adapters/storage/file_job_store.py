"""JobStore kept as one JSON file per run in workdirs/jobs/ (<job_id>.json)."""

import json
from pathlib import Path

from runner.domain.errors import JobNotFoundError
from runner.domain.job import Job, JobState
from runner.ports.job_store import JobStore

JOBS_DIR = Path(__file__).resolve().parents[2] / "workdirs" / "jobs"


class FileJobStore(JobStore):
    def __init__(self, jobs_dir=None):
        self.jobs_dir = Path(jobs_dir if jobs_dir is not None else JOBS_DIR)   # read at creation: tests can redirect it

    def save(self, job):
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        data = {
            "job_id": job.job_id,
            "exam_id": job.exam_id,
            "segment": job.segment,
            "method_name": job.method_name,
            "series": job.series,
            "source_dir": job.source_dir,
            "state": job.state.value,
            "workdir": str(job.workdir) if job.workdir else None,
            "checkpoint": job.checkpoint,
            "exam_date": job.exam_date,
            "method_params": job.method_params,
            "multicenter": job.multicenter,
            "seg_series": job.seg_series,
            "series_uids": job.series_uids,
            "qc": job.qc,
            "qc_dir": str(job.qc_dir) if job.qc_dir else None,
            "ext_seg": str(job.ext_seg) if job.ext_seg else None,
        }
        path = self.jobs_dir / f"{job.job_id}.json"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def load(self, job_id):
        path = self.jobs_dir / f"{job_id}.json"
        if not path.exists():
            raise JobNotFoundError(job_id)
        data = json.loads(path.read_text(encoding="utf-8"))
        return Job(
            job_id=data["job_id"],
            exam_id=data["exam_id"],
            segment=data["segment"],
            method_name=data["method_name"],
            series=data["series"],
            source_dir=data["source_dir"],
            state=JobState(data["state"]),
            workdir=Path(data["workdir"]) if data["workdir"] else None,
            checkpoint=data["checkpoint"],
            exam_date=data.get("exam_date"),
            method_params=data.get("method_params"),
            multicenter=data.get("multicenter"),
            seg_series=data["seg_series"],
            # JSON keys are text: numbers again; absent in jobs written before
            series_uids={int(n): uid for n, uid in data["series_uids"].items()} if data.get("series_uids") else None,
            qc=data.get("qc", "off"),
            qc_dir=Path(data["qc_dir"]) if data.get("qc_dir") else None,
            ext_seg=Path(data["ext_seg"]) if data.get("ext_seg") else None,
        )

    def load_exam_jobs(self, exam_id):
        jobs = []
        for path in sorted(self.jobs_dir.glob(f"{exam_id}-*.json")):
            job = self.load(path.stem)
            if job.exam_id == exam_id:   # the file name pattern alone could match a longer exam id
                jobs.append(job)
        return jobs
