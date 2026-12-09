"""Port DoctorNoteStore: keep the doctor's notes and their images, without saying where.
The note window and the report generator only know this port."""

from abc import ABC, abstractmethod

from runner.domain.doctor_note import DoctorNote, NoteImage


class DoctorNoteStore(ABC):
    @abstractmethod
    def load_note(self, exam_id: str, segment: str, method: str) -> DoctorNote | None:
        """The note of this block, or None if there is none."""
        ...

    @abstractmethod
    def add_image(self, exam_id: str, segment: str, method: str, source: str) -> str:
        """Copy the image chosen by the doctor into the store; returns its name there (for NoteImage.file)."""
        ...

    @abstractmethod
    def save(self, note: DoctorNote) -> None:
        """Keep the note, replacing the block's previous one; images it no longer lists are deleted."""
        ...

    @abstractmethod
    def image_path(self, note: DoctorNote, image: NoteImage) -> str:
        """Where the report can read this image."""
        ...
