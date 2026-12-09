"""DoctorNoteStore on disk: one JSON per block and its images, in workdirs/doctor_notes/<exam>/."""
import json
from datetime import datetime
from pathlib import Path
from PIL import Image
from runner.ports.doctor_note_store import DoctorNoteStore
from runner.domain.doctor_note import NoteImage, DoctorNote
from dataclasses import asdict

NOTES_DIR = Path(__file__).resolve().parents[2]/"workdirs"/"doctor_notes"
MAX_SIDE = 1600 #px: enough for the PDF, keeps it light

class FileDoctorNoteStore(DoctorNoteStore):
    def __init__(self, notes_dir=None):
        self.notes_dir = Path(notes_dir if notes_dir is not None else NOTES_DIR)

    def _note_file(self, exam_id, segment, method):
        """Locate the block's note: <exam>/<segment>_<method>.json."""
        return self.notes_dir / exam_id / f"{segment}_{method}.json"

    def _image_dir(self, exam_id, segment, method):
        """Locate the folder holding the block's images."""
        return self.notes_dir / exam_id / f"{segment}_{method}"

    def load_note(self, exam_id, segment, method):
        """Read the block's note from its JSON; None if the doctor never wrote one."""
        path = self._note_file(exam_id, segment, method)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return DoctorNote(
            exam_id=data["exam_id"], segment=data["segment"], method=data["method"], text=data["text"],
            images=tuple(NoteImage(**image) for image in data["images"]),
            seen_job_id=data["seen_job_id"], author=data["author"],
            updated_at=datetime.fromisoformat(data["updated_at"])
        )

    def add_image(self, exam_id, segment, method, source):
        """Pick a free name (1.png, 2.png...), copy the image there reduced to MAX_SIDE, return the name."""
        folder = self._image_dir(exam_id, segment, method)
        folder.mkdir(parents=True, exist_ok=True)
        numbers = [int (p.stem) for p in folder.glob("*.png") if p.stem.isdigit()]
        name = f"{max(numbers, default=0) + 1}.png"
        with Image.open(source) as image:
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            if image.mode not in ("RGB", "RGBA", "L"):
                image = image.convert("RGB")
            image.save(folder / name)
        return name

    def save(self, note):
        """Write the block's note (replacing the previous one) and delete the images it no longer lists."""
        path = self._note_file(note.exam_id, note.segment, note.method)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(note)
        data["updated_at"] = note.updated_at.isoformat()      # JSON has no date type: kept as text
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        kept = {image.file for image in note.images}
        for image_file in self._image_dir(note.exam_id, note.segment, note.method).glob("*.png"):
            if image_file.name not in kept:
                image_file.unlink()                               # removed by the doctor, or added then not kept

    def image_path(self, note, image):
        """Where the report reads this image."""
        return str(self._image_dir(note.exam_id, note.segment, note.method) / image.file)
