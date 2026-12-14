"""PacsExamCliRetriever without any PACS: a fake Find lists the exam's series, a fake Move "receives" files
for the series Telemis would send. Checks what is asked to the PACS, what is transferred and what is reported."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from adapters.pacs.pacs_exam_cli_retriever import KEEP, PacsExamCliRetriever
from runner.ports.exam_retriever import (DeidentificationMode, ExamNotFoundError, IncompleteRetrievalError,
                                   SeriesNotFoundError)

EXAM = "CL0TEST"
ON_PACS = {15: "T2mapping 2D TRA 17Echos CUISSES", 18: "VIBE_3TE_CUISSES", 19: "VIBE_3TE_CUISSES"}


class FakeFind:
    """The PACS answer to a SERIES-level C-FIND: one record per series (metadata only, no image)."""
    def __init__(self, series=ON_PACS):
        self.series = series
        self.asked = []

    def search_data(self, criteria):
        self.asked.append((criteria.level, criteria.patient_id))
        if criteria.patient_id != EXAM:
            return []
        return [SimpleNamespace(SeriesNumber=str(n), SeriesDescription=desc, StudyInstanceUID="study-1",
                                SeriesInstanceUID=f"uid-{n}") for n, desc in self.series.items()]


class FakeServer:
    def __init__(self):
        self.stopped = False

    def shutdown(self):
        self.stopped = True


def fake_move(undelivered=(), failing=False):
    """A Move class whose C-MOVE writes 2 files per series in the sorted layout, except the undelivered ones."""
    class FakeMove:
        created = []

        def __init__(self, config, output_dir="output_dir", anonymizer=None):
            self.output_dir, self.anonymizer = output_dir, anonymizer
            self.server = FakeServer()
            self.moved = []
            self.ae = SimpleNamespace(start_server=lambda address, block, evt_handlers: self.server)
            FakeMove.created.append(self)

        def _handle_store(self, event):
            pass

        def move_data(self, criteria):
            if failing:
                raise ConnectionError("Telemis dropped the association")
            self.moved.append(criteria.series_instance_uid)
            n = int(criteria.series_instance_uid.split("-")[1])
            if n in undelivered:
                return 0
            folder = Path(self.output_dir) / EXAM / f"{n}_{ON_PACS[n]}"
            folder.mkdir(parents=True, exist_ok=True)
            for i in range(2):
                (folder / f"{n}-{i}.dcm").write_bytes(b"x")
            return 2

        def final_global_sort(self):
            pass   # files are written already sorted

    return FakeMove


def _retriever(move_cls, find=None):
    return PacsExamCliRetriever(finder=find or FakeFind(), mover_factory=move_cls)


def test_only_the_requested_series_are_transferred(tmp_path):
    move = fake_move()
    result = _retriever(move).retrieve_exam(EXAM, tmp_path, series=[18, 19])

    [mover] = move.created
    assert mover.moved == ["uid-18", "uid-19"]                        # series 15 never transferred
    assert [(s.series_id, s.number_of_files) for s in result.series_retrieved] == [("18", 2), ("19", 2)]
    assert result.series_retrieved[0].series_directory.endswith("18_VIBE_3TE_CUISSES")
    assert result.deidentification_mode is DeidentificationMode.CLINICAL


def test_no_series_given_retrieves_the_whole_exam(tmp_path):
    move = fake_move()
    _retriever(move).retrieve_exam(EXAM, tmp_path)

    assert move.created[0].moved == ["uid-15", "uid-18", "uid-19"]


def test_files_are_anonymized_keeping_height_and_weight(tmp_path):
    move = fake_move()
    _retriever(move).retrieve_exam(EXAM, tmp_path, series=[18])

    assert move.created[0].anonymizer.keep == KEEP == (0x00101020, 0x00101030)


def test_a_series_missing_on_the_pacs_stops_everything_before_any_transfer(tmp_path):
    move = fake_move()
    with pytest.raises(SeriesNotFoundError) as error:
        _retriever(move).retrieve_exam(EXAM, tmp_path, series=[18, 81])

    assert error.value.missing == [81]
    assert move.created == []                                         # no Move, nothing asked to Telemis


def test_unknown_exam(tmp_path):
    with pytest.raises(ExamNotFoundError):
        _retriever(fake_move()).retrieve_exam("NOPE", tmp_path, series=[18])


def test_a_series_sent_but_not_received_is_an_incomplete_retrieval(tmp_path):
    move = fake_move(undelivered={19})
    with pytest.raises(IncompleteRetrievalError) as error:
        _retriever(move).retrieve_exam(EXAM, tmp_path, series=[18, 19])

    assert (error.value.expected_series, error.value.received_series) == ([18, 19], [18])
    assert move.created[0].server.stopped


def test_reception_is_stopped_even_when_a_transfer_fails(tmp_path):
    move = fake_move(failing=True)
    with pytest.raises(ConnectionError):
        _retriever(move).retrieve_exam(EXAM, tmp_path, series=[18])

    assert move.created[0].server.stopped                             # the port is free for the next retrieval


@pytest.mark.parametrize("mode", [DeidentificationMode.ANONYMIZE, DeidentificationMode.PSEUDONYMIZE])
def test_only_clinical_mode_is_implemented(tmp_path, mode):
    find = FakeFind()
    with pytest.raises(NotImplementedError):
        _retriever(fake_move(), find).retrieve_exam(EXAM, tmp_path, series=[18], mode=mode)
    assert find.asked == []                                           # refused before asking the PACS


def test_objects_without_a_series_number_are_ignored(tmp_path):
    """Seen on the station: Telemis also lists objects with an empty SeriesNumber (e.g. a structured report)."""
    class FindWithAReport(FakeFind):
        def search_data(self, criteria):
            return super().search_data(criteria) + [SimpleNamespace(SeriesNumber=None, SeriesDescription="SR",
                                                                     StudyInstanceUID="study-1", SeriesInstanceUID="uid-sr")]
    move = fake_move()
    _retriever(move, FindWithAReport()).retrieve_exam(EXAM, tmp_path)

    assert move.created[0].moved == ["uid-15", "uid-18", "uid-19"]   # the whole exam, without the numberless object


def test_the_pacs_is_asked_for_the_series_of_the_exam(tmp_path):
    find = FakeFind()
    _retriever(fake_move(), find).retrieve_exam(EXAM, tmp_path, series=[18])
    assert find.asked == [("SERIES", EXAM)]


def test_a_series_number_used_by_several_studies_is_refused_before_any_transfer(tmp_path):
    """Seen on the station (TDAD261104): an exam gathering several studies, each numbering its series from 1."""
    from runner.ports.exam_retriever import DuplicateSeriesError

    class TwoStudies(FakeFind):
        def search_data(self, criteria):
            return super().search_data(criteria) + [SimpleNamespace(SeriesNumber="18", SeriesDescription="DIXON_FOREARM",
                                                                     StudyInstanceUID="study-2", SeriesInstanceUID="uid-18b")]
    move = fake_move()
    with pytest.raises(DuplicateSeriesError) as error:
        _retriever(move, TwoStudies()).retrieve_exam(EXAM, tmp_path, series=[18, 19])

    assert error.value.duplicates == {18: ["VIBE_3TE_CUISSES", "DIXON_FOREARM"]}
    assert move.created == []                                         # nothing asked to Telemis


def test_the_series_chosen_in_the_list_is_the_one_transferred_when_its_number_is_used_twice(tmp_path):
    """Same exam, but the technicien clicked the 18 of the first study in MuReport's list: its UID tells them apart."""
    class TwoStudies(FakeFind):
        def search_data(self, criteria):
            return super().search_data(criteria) + [SimpleNamespace(SeriesNumber="18", SeriesDescription="DIXON_FOREARM",
                                                                     StudyInstanceUID="study-2", SeriesInstanceUID="uid-18b")]
    move = fake_move()
    _retriever(move, TwoStudies()).retrieve_exam(EXAM, tmp_path, series=[18, 19], series_uids={18: "uid-18"})

    assert move.created[0].moved == ["uid-18", "uid-19"]              # the forearm 18 is never asked for
