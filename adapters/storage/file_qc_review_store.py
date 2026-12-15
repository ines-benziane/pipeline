"""QC reviews kept inside the results JSON they check, in a "qc_reviews" list:
the original in the run folder (workdirs/<job_id>/) and the copy read by the report (workdirs/results/)."""
import json
import os
import shutil
from pathlib import Path
from datetime import datetime
from enum import Enum
from dataclasses import asdict
from runner.application.job_runner import  RESULT_DIR, WORKDIR_ROOT
from runner.domain.qc_review import (QCReview, ReviewStatus, MapCheck, MapDecision, SegmentationCheck, ErrorCounts,
                              MuscleError, Side, Grade, SegmentationDecision)
from runner.ports.qc_review_store import QCReviewStore, QCReviewStoreError


class FileQCReviewStore(QCReviewStore):
    def __init__(self, result_dir: Path = RESULT_DIR, working_dir : Path = WORKDIR_ROOT):
        self.result_dir = Path(result_dir)
        self.working_dir = Path(working_dir)
        self._read_cache = {}   # path -> ((modification time, size), content): a results file is read again only if it changed

    def save(self, qc: QCReview) -> None:
        """Write the QC in the results it checks: the original in the run folder, and the copy read by the
        report if that copy still comes from the same run (after a rerun it doesn't: the QC isn't about it)."""
        pattern = f"{qc.exam_id}_*_{qc.segment}_{qc.method}_*.json"
        run_paths = sorted((self.working_dir / qc.job_id).glob(pattern))
        if not run_paths:
            raise QCReviewStoreError(f"no results of run {qc.job_id} to attach the QC {qc.qc_id} to")
        original = run_paths[0]
        current = self.result_dir / original.name
        try:
            self._write_qc(original, qc)
            if current.exists() and self._read(current)["metadata"].get("job_id") == qc.job_id:
                self._write_qc(current, qc)
        except OSError as e:
            raise QCReviewStoreError(f"cannot write QC review {qc.qc_id}: {e}") from e

    def list_for_block(self, exam_id: str, segment: str, method: str) -> list[QCReview]:
        pattern = f"{exam_id}_*_{segment}_{method}_*.json"
        paths = sorted(self.result_dir.glob(pattern))
        qcs = []
        for path in paths:
            data = self._read(path)
            for qc_data in data.get("qc_reviews", []):   # no key: never checked
                qcs.append(_qc_from_dict(qc_data))       # dict -> QCReview
        return qcs

    def report_run_id(self, exam_id: str, segment: str, method: str) -> str | None:
        paths = sorted(self.result_dir.glob(f"{exam_id}_*_{segment}_{method}_*.json"))
        return self._read(paths[0])["metadata"].get("job_id") if paths else None

    def _read(self, path: Path) -> dict:
        """The content of a results file. These files are large and on the network share: each one is read once,
        and again only once its modification time changed (after a save, or a new run)."""
        info = path.stat()
        modified = (info.st_mtime_ns, info.st_size)   # size too: a share may round the time of two quick saves
        cached = self._read_cache.get(path)
        if cached is not None and cached[0] == modified:
            return cached[1]
        data = json.loads(path.read_text(encoding="utf-8"))
        self._read_cache[path] = (modified, data)
        return data

    def _write_qc(self, path: Path, qc: QCReview) -> None:
        """Add the QC to the "qc_reviews" list of the results JSON `path`.
        A QC done in two sittings (saved as a draft, finished later) keeps its qc_id: its draft is replaced,
        so the list holds each QC once. A QC with a new qc_id is just added."""
        data = dict(self._read(path))      # a copy: the cache changes only once the file is written
        others = [r for r in data.get("qc_reviews", []) if r["qc_id"] != qc.qc_id]
        others.append(json.loads(json.dumps(asdict(qc), default=_to_json_value)))   # as the file holds it: text dates and values
        data["qc_reviews"] = others
        text = json.dumps(data, default=_to_json_value, indent=2, ensure_ascii=False)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        shutil.copymode(path, tmp)         # same rights as before (techniciens write too)
        os.replace(tmp, path)              # all at once: a network cut leaves the old file whole
        info = path.stat()
        self._read_cache[path] = ((info.st_mtime_ns, info.st_size), data)   # no reading it again


def _to_json_value(value):
    """json.dumps cannot read Enum or datetime, this fun does it"""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"cannot write {type(value).__name__} to JSON")

def _map_check_from_dict(data: dict) -> MapCheck:
    decision = data["decision"]
    return MapCheck(
        decision=MapDecision(decision) if decision else None,
        reason=data["reason"],
        comment=data["comment"],
    )


def _segmentation_check_from_dict(data: dict) -> SegmentationCheck:
    grade = data["grade"]
    decision = data["decision"]
    errors = []
    for error in data["errors"]:                      # list of dict -> list of MuscleError
        errors.append(MuscleError(error["muscle"], error["other"], Side(error["side"])))
    return SegmentationCheck(
        counts=ErrorCounts(**data["counts"]),         # {"large": 0, ...} -> ErrorCounts
        grade=Grade(grade) if grade else None,
        decision=SegmentationDecision(decision) if decision else None,
        reason=data["reason"],
        comment=data["comment"],
        errors=tuple(errors),                         # JSON gives a list, the QC wants a tuple
        shifted=data.get("shifted"),                  # absent from the QCs written before the question existed
    )



def _qc_from_dict(data: dict) -> QCReview:
    validated_at = data["validated_at"]
    return QCReview(
        qc_id=data["qc_id"],
        exam_id=data["exam_id"],
        segment=data["segment"],
        method=data["method"],
        biomarker=data["biomarker"],
        job_id=data["job_id"],
        status=ReviewStatus(data["status"]),                    # texte → Enum
        author=data["author"],
        started_at=datetime.fromisoformat(data["started_at"]),  # texte → date
        rules_version=data["rules_version"],
        map=_map_check_from_dict(data["map"]),                        
        segmentation=_segmentation_check_from_dict(data["segmentation"]), 
        validated_at=datetime.fromisoformat(validated_at) if validated_at else None,
        duration_s=data["duration_s"],
        copied_from=data["copied_from"],
        manual_segmentation=data.get("manual_segmentation", False),   # absent from the older QCs
    )