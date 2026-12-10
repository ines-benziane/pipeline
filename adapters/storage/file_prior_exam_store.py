"""PriorExamStore on disk: one JSON per exam in workdirs/prior_exams/."""

import json
from pathlib import Path
from runner.ports.prior_exam_store import PriorExamStore
from runner.domain.prior_exam import BlockSeries, PriorExamChoice
from datetime import datetime

PRIOR_EXAMS_DIR = Path(__file__).resolve().parents[2] / "workdirs" / "prior_exams"

class FilePriorExamStore(PriorExamStore):
    def __init__(self, prior_exams_dir=None):
        self.prior_exams_dir = Path(prior_exams_dir if prior_exams_dir is not None else PRIOR_EXAMS_DIR)

    def _file(self, exam_id):
        return self.prior_exams_dir / f"{exam_id}.json"
    
    def save(self, choice):
        self.prior_exams_dir.mkdir(parents=True, exist_ok=True)
        data = {
            "exam_id": choice.exam_id, "prior_id": choice.prior_id, "prior_date": choice.prior_date,
            "prior_series": [{"segment": segment, "method": method,
                            "series": list(block.series), "seg_series": list(block.seg_series)}
                            for (segment, method), block in choice.prior_series.items()],
            "chosen_by": choice.chosen_by, "chosen_at": choice.chosen_at.isoformat(),
        }
        self._file(choice.exam_id).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def load(self, exam_id):
        """Read the choice of this exam; None if no prior exam was chosen."""
        path = self._file(exam_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return PriorExamChoice(
            exam_id=data["exam_id"], prior_id=data["prior_id"], prior_date=data["prior_date"],
            prior_series={(b["segment"], b["method"]): BlockSeries(tuple(b["series"]), tuple(b["seg_series"]))
                        for b in data["prior_series"]},
            chosen_by=data["chosen_by"], chosen_at=datetime.fromisoformat(data["chosen_at"]),
        )
