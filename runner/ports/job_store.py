"""Port JobStore: keep and read back the runs (jobs), without saying where they are kept.
The application layer (job_runner, resume) and the QC window only know this port."""

from abc import ABC, abstractmethod

from runner.domain.job import Job


class JobStore(ABC):
    @abstractmethod
    def save(self, job: Job) -> None:
        """Keep the job; saving it again replaces it."""
        ...

    @abstractmethod
    def load(self, job_id: str) -> Job:
        """The job with this id. Raises JobNotFoundError if there is none."""
        ...

    @abstractmethod
    def load_exam_jobs(self, exam_id: str) -> list[Job]:
        """Every run of the exam; empty list if it was never run."""
        ...
