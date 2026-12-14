"""Retrieves an exam's series from Telemis, for clinical exams ("exam cli").
Each file is anonymized in memory before being written,
keeping the patient's weight and size for the medical report's header."""

from datetime import datetime
from pathlib import Path

from dicom.config.server_config import TelemisConfig
from dicom.services.find import Find
from dicom.services.move import Move
from dicom.services.search_criteria import SearchCriteria
from runner.ports.exam_retriever import (DeidentificationMode, DuplicateSeriesError, ExamNotFoundError, ExamRetrievalResult,
                                   ExamRetriever, IncompleteRetrievalError, RetrievedSeries, SeriesNotFoundError)
from pynetdicom import evt
from dicom.config.user_config import UserConfig
from dicom.controllers.anonym_controller import AnonymController

KEEP = (0x00101020, 0x00101030)  # PatientSize, PatientWeight: shown in the report header

class PacsExamCliRetriever(ExamRetriever) :
    def __init__ (self, finder=None, mover_factory=None):
        self.finder = finder or Find(TelemisConfig)
        self.mover_factory = mover_factory or Move


    def retrieve_exam(self, exam_id, destination_dir, *, series=None, series_uids=None,
                      mode=DeidentificationMode.CLINICAL):
        """Retrieve the series of a clinical exam from Telemis, anonymized in memory (see the port for the errors)."""
        if mode is not DeidentificationMode.CLINICAL:
            raise NotImplementedError(f"{mode.value}: only clinical retrieval is implemented")
        found = self._series_of(exam_id)
        wanted = _pick(found, series, exam_id, series_uids)
        self._transfer(wanted, destination_dir)
        return _result(exam_id, destination_dir, wanted, mode)

    def _series_of(self, exam_id):
        """Series of the exam on the PACS: {series number: [series with that number]}. Usually one per number,
        but an exam gathering several studies can use the same number in each (the PACS gives it as text)."""
        result = self.finder.search_data(SearchCriteria(level="SERIES", patient_id=exam_id))
        if not result:
            raise ExamNotFoundError(exam_id)   # also when the PACS is unreachable: Find returns [] in both cases
        # some objects stored with the exam have no series number (structured reports, presentation states,
        # screenshots): they are not images a method can use and cannot be asked for, so they are left out
        found = {}
        for ds in result:
            if getattr(ds, "SeriesNumber", None) not in (None, ""):
                found.setdefault(int(ds.SeriesNumber), []).append(ds)
        return found
    
    def _transfer(self, wanted, destination_dir):
        """C-MOVE of the wanted series, each file anonymized in memory on reception, then sorted into
        destination_dir/<exam_id>/<series number>_<description>/ (same layout as a hand-given Source directory)."""
        mover = self.mover_factory(TelemisConfig, output_dir=destination_dir, anonymizer=AnonymController(keep=KEEP))
        # reception server: Telemis sends the files to this machine (IP and port declared in Telemis, see user_config)
        scp = mover.ae.start_server((UserConfig.IP, UserConfig.PORT), block=False,
                                    evt_handlers=[(evt.EVT_C_STORE, mover._handle_store)])
        try:
            for ds in (ds for same_number in wanted.values() for ds in same_number):
                mover.move_data(SearchCriteria(level="SERIES", study_instance_uid=ds.StudyInstanceUID,
                                               series_instance_uid=ds.SeriesInstanceUID))
        finally:
            scp.shutdown()   # even after an error: otherwise the port stays taken and the next retrieval fails
        mover.final_global_sort()


def _pick(found, series, exam_id, series_uids=None):
    """Series to transfer, {number: [series]}: all of them if series is None, else the requested ones, which must
    exist on the PACS and be unique in the exam (never one of several picked at random).
    series_uids: {number: SeriesInstanceUID} of the series chosen in MuReport's list; it tells apart two studies
    of the exam using the same number (e.g. two series 13, only one is the T2)."""
    if series is None:
        return found
    missing = [n for n in series if n not in found]
    if missing:
        raise SeriesNotFoundError(exam_id, missing)   # a typo in the series numbers: nothing transferred
    found = dict(found)
    for number, uid in (series_uids or {}).items():   # keep only the chosen one of a number used twice
        chosen = [ds for ds in found.get(int(number), []) if str(getattr(ds, "SeriesInstanceUID", "")) == uid]
        if chosen:
            found[int(number)] = chosen
    duplicates = {n: [str(getattr(ds, "SeriesDescription", "")) for ds in found[n]] for n in series if len(found[n]) > 1}
    if duplicates:
        raise DuplicateSeriesError(exam_id, duplicates)
    return {n: found[n] for n in series}


def _result(exam_id, destination_dir, wanted, mode):
    """Check that every wanted series was received (a C-MOVE can end without delivering anything,
    e.g. when Telemis cannot reach this machine), then report what was retrieved."""
    exam_dir = Path(destination_dir) / exam_id
    retrieved = []
    for n in wanted:
        folders = sorted(exam_dir.glob(f"{n}_*"))   # <number>_<description>, as sorted by Move
        files = [f for f in folders[0].iterdir() if f.is_file()] if folders else []
        if files:
            retrieved.append(RetrievedSeries(series_id=str(n), number_of_files=len(files), series_directory=str(folders[0])))
    if len(retrieved) < len(wanted):
        raise IncompleteRetrievalError(expected_series=list(wanted),
                                       received_series=[int(s.series_id) for s in retrieved])
    return ExamRetrievalResult(exam_id=exam_id, destination_dir=str(destination_dir), series_retrieved=retrieved,
                               deidentification_mode=mode, time=datetime.now())
