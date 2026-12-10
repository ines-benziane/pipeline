"""ReportSession and the prior exam: after the sections, the Run computes the chosen prior exam's blocks still
without results, from the PACS, with the settings of the matching section; the report shows the prior exam."""

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import session as session_module  # noqa: E402

from adapters.storage.file_prior_exam_store import FilePriorExamStore  # noqa: E402
from runner.domain.prior_exam import BlockSeries, PriorExamChoice  # noqa: E402

EXAM, PRIOR = "CL0TEST", "CL0PRIOR"


def _session():
    return session_module.ReportSession(on_progress=lambda text: None, on_section_status=lambda s, st: None,
                                        on_done=lambda error: None, on_report_done=lambda error, path: None)


def _sections_settings():
    return [{"method": ("t2map_3exp", {"fixed_fat": "1"}), "acquisition_id": {None: {"thighs": None}},
             "output_dir": "/out/t2", "qc": "global"},
            {"method": ("dixon3pt", {}), "acquisition_id": {None: {"thighs": None}}, "output_dir": "/out/ff", "qc": "off"}]


def test_the_prior_blocks_without_results_are_computed_from_the_pacs(monkeypatch):
    FilePriorExamStore().save(PriorExamChoice(EXAM, PRIOR, "2025-06-12", {
        ("thighs", "dixon3pt"): BlockSeries((21, 22)),
        ("thighs", "t2map_3exp"): BlockSeries((20,), (21, 22))}, "tech", datetime(2026, 12, 10)))
    monkeypatch.setattr(session_module.FileQCReviewStore, "report_run_id", lambda self, exam, seg, method: None)
    calls = []
    monkeypatch.setattr(session_module, "run_pipeline", lambda **kwargs: calls.append(kwargs))

    error = _session()._compute_prior_exam(EXAM, _sections_settings())

    assert error is None
    by_method = {c["method"][0]: c for c in calls}
    assert by_method["dixon3pt"]["exam_id"] == PRIOR and by_method["dixon3pt"]["source_dir"] is None   # the PACS
    assert (by_method["dixon3pt"]["series"], by_method["dixon3pt"]["output_dir"]) == ([21, 22], "/out/ff")
    assert (by_method["t2map_3exp"]["series"], by_method["t2map_3exp"]["seg_series"]) == ([20], [21, 22])
    assert by_method["t2map_3exp"]["method"] == ("t2map_3exp", {"fixed_fat": "1"})       # same settings as its section


def test_no_prior_exam_chosen_nothing_more_is_computed(monkeypatch):
    calls = []
    monkeypatch.setattr(session_module, "run_pipeline", lambda **kwargs: calls.append(kwargs))
    assert _session()._compute_prior_exam(EXAM, _sections_settings()) is None and calls == []


def test_a_failing_prior_block_is_reported(monkeypatch):
    from runner.domain.errors import PipelineError
    FilePriorExamStore().save(PriorExamChoice(EXAM, PRIOR, "2025-06-12", {("thighs", "dixon3pt"): BlockSeries((21, 22))},
                                              "tech", datetime(2026, 12, 10)))
    monkeypatch.setattr(session_module.FileQCReviewStore, "report_run_id", lambda self, exam, seg, method: None)

    def fail(**kwargs):
        raise PipelineError("Series 21, 22 not found for exam CL0PRIOR")
    monkeypatch.setattr(session_module, "run_pipeline", fail)

    error = _session()._compute_prior_exam(EXAM, _sections_settings())
    assert PRIOR in error and "not found" in error
