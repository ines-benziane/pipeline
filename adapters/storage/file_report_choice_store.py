"""ReportChoiceStore on disk: one JSON per exam in workdirs/report_choices/."""

import json
from datetime import datetime
from pathlib import Path

from runner.domain.report_plan import ReportChoice
from runner.ports.report_choice_store import ReportChoiceStore

REPORT_CHOICES_DIR = Path(__file__).resolve().parents[2] / "workdirs" / "report_choices"


class FileReportChoiceStore(ReportChoiceStore):
    def __init__(self, report_choices_dir=None):
        self.report_choices_dir = Path(report_choices_dir if report_choices_dir is not None else REPORT_CHOICES_DIR)

    def _file(self, exam_id):
        return self.report_choices_dir / f"{exam_id}.json"

    def save(self, choice):
        self.report_choices_dir.mkdir(parents=True, exist_ok=True)
        data = {
            "exam_id": choice.exam_id,
            "left_out_blocks": [list(block) for block in choice.left_out_blocks],
            "left_out_notes": [list(block) for block in choice.left_out_notes],
            "chosen_by": choice.chosen_by,
            "chosen_at": choice.chosen_at.isoformat() if choice.chosen_at else None,
        }
        self._file(choice.exam_id).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def load(self, exam_id):
        path = self._file(exam_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return ReportChoice(
            exam_id=data["exam_id"],
            left_out_blocks=tuple(tuple(block) for block in data["left_out_blocks"]),
            left_out_notes=tuple(tuple(block) for block in data["left_out_notes"]),
            chosen_by=data["chosen_by"],
            chosen_at=datetime.fromisoformat(data["chosen_at"]) if data["chosen_at"] else None,
        )
