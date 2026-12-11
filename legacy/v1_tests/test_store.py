"""Tests for src/store.py. Each test gets its own empty database file."""
import copy
import sqlite3

import pytest

from src import store
from src.store import SAMPLE_RESULT


@pytest.fixture(autouse=True)
def fresh_database(tmp_path, monkeypatch):
    """Points the store at a new database file in a temporary folder for every test."""
    monkeypatch.setattr(store, "DB_FILE", tmp_path / "test.db")


def test_save_then_read_back_gives_the_same_data():
    analysis_id = store.save_analysis(SAMPLE_RESULT)
    record = store.get_analysis(analysis_id)
    for key in SAMPLE_RESULT:
        assert record[key] == SAMPLE_RESULT[key], key


def test_ids_count_up():
    assert store.save_analysis(SAMPLE_RESULT) == 1
    assert store.save_analysis(SAMPLE_RESULT) == 2


def test_evidence_marks_cited_tickets_with_quote_and_reason():
    evidence = store.get_analysis(store.save_analysis(SAMPLE_RESULT))["evidence"]
    by_id = {row["ticket_id"]: row for row in evidence}
    assert by_id["INC00216"]["cited"] is True
    assert by_id["INC00216"]["quote"] == "session dropped after idle"
    assert by_id["INC00216"]["bm25_rank"] == 1 and by_id["INC00216"]["fused_score"] == 0.0325
    assert by_id["INC00211"]["cited"] is False and by_id["INC00211"]["quote"] is None


def test_cited_ticket_that_was_not_a_candidate_is_still_recorded():
    result = copy.deepcopy(SAMPLE_RESULT)
    result["recommendation"]["paths"][0]["evidence"].append({"ticket_id": "INC00999", "quote": "q", "reason": "r"})
    evidence = store.get_analysis(store.save_analysis(result))["evidence"]
    extra = next(row for row in evidence if row["ticket_id"] == "INC00999")
    assert extra["cited"] is True and extra["bm25_rank"] is None


def test_feedback_is_saved_and_recommendation_feedback_sets_decided_at():
    analysis_id = store.save_analysis(SAMPLE_RESULT)
    store.save_feedback(analysis_id, "INC00216", "useful")
    assert store.get_analysis(analysis_id)["timing"]["decided_at"] is None
    store.save_feedback(analysis_id, "recommendation", "incorrect", "wrong cause")
    record = store.get_analysis(analysis_id)
    assert [(f["target"], f["verdict"], f["comment"]) for f in record["feedback"]] == \
        [("INC00216", "useful", ""), ("recommendation", "incorrect", "wrong cause")]
    first_decision = record["timing"]["decided_at"]
    assert first_decision is not None
    store.save_feedback(analysis_id, "recommendation", "useful")
    assert store.get_analysis(analysis_id)["timing"]["decided_at"] == first_decision


@pytest.mark.parametrize("target, verdict", [("recommendation", "great"), ("not-a-ticket", "useful"), ("", "useful")])
def test_bad_feedback_is_refused(target, verdict):
    analysis_id = store.save_analysis(SAMPLE_RESULT)
    with pytest.raises(ValueError):
        store.save_feedback(analysis_id, target, verdict)


def test_feedback_for_unknown_analysis_is_refused():
    with pytest.raises(ValueError, match="No analysis"):
        store.save_feedback(42, "recommendation", "useful")


def test_unknown_analysis_cannot_be_read():
    with pytest.raises(ValueError, match="No analysis"):
        store.get_analysis(42)


def test_bad_result_is_refused_and_nothing_is_written():
    result = dict(SAMPLE_RESULT, outcome="maybe")
    with pytest.raises(ValueError, match="Unknown outcome"):
        store.save_analysis(result)
    with pytest.raises(ValueError, match="missing"):
        store.save_analysis({"ticket": {}})
    store.init_db()
    with sqlite3.connect(store.DB_FILE) as connection:
        assert connection.execute("SELECT COUNT(*) FROM analyses").fetchone()[0] == 0


def set_decided_at(analysis_id: int, decided_at: str) -> None:
    """Takes an analysis id and a decision time; writes it straight into ticket_timing for the test."""
    with sqlite3.connect(store.DB_FILE) as connection:
        connection.execute("UPDATE ticket_timing SET decided_at = ? WHERE analysis_id = ?", (decided_at, analysis_id))


def test_hours_between():
    assert store.hours_between("2026-09-25 17:08", "2026-09-27 13:16") == pytest.approx(44.1333, abs=0.001)
    assert store.hours_between("2026-12-10T10:00:00", "2026-12-10T10:30:00") == 0.5
    assert store.hours_between("2026-12-10 10:00", "") is None
    assert store.hours_between("2026-12-10 10:00", "not a date") is None
    assert store.hours_between("2026-12-10 10:00", "2026-12-09 10:00") is None


def test_hours_between_mixes_utc_and_local_times():
    local_start = store.parse_time("2026-12-10T10:00:00+00:00")  # the same moment, in local time
    one_hour_later_local = (local_start.replace(microsecond=0)).isoformat()
    assert store.hours_between("2026-12-10T09:00:00Z", one_hour_later_local) == 1.0


def test_evidence_without_ticket_id_is_skipped():
    result = copy.deepcopy(SAMPLE_RESULT)
    result["similar"].append({"title": "no id"})
    result["recommendation"]["paths"][0]["evidence"].append({"quote": "no id either"})
    evidence = store.get_analysis(store.save_analysis(result))["evidence"]
    assert [row["ticket_id"] for row in evidence] == ["INC00216", "INC00211"]


def test_manual_baseline_matches_the_csv():
    manual = store.mttr_report()["manual"]
    assert manual["count"] == 850
    assert manual["overall"] == pytest.approx(37.8, abs=0.01)
    assert manual["by_priority"]["P1"] < manual["by_priority"]["P2"] < manual["by_priority"]["P3"] < manual["by_priority"]["P4"]


def test_assisted_is_empty_until_an_agent_decides():
    store.save_analysis(SAMPLE_RESULT)
    report = store.mttr_report()
    assert report["assisted"]["count"] == 0 and report["assisted"]["overall"] is None
    assert report["time_saved_percent"] is None and report["unit"] == "hours"


def test_assisted_uses_created_to_decided_per_priority():
    first = store.save_analysis(SAMPLE_RESULT)  # priority P2, created 10:00
    second = store.save_analysis(SAMPLE_RESULT)
    set_decided_at(first, "2026-12-10T11:00:00")   # 1 hour
    set_decided_at(second, "2026-12-10T13:00:00")  # 3 hours
    report = store.mttr_report()
    assert report["assisted"] == {
        "overall": 2.0, "by_priority": {"P1": None, "P2": 2.0, "P3": None, "P4": None}, "count": 2,
    }
    assert report["time_saved_percent"] == pytest.approx(100 * (report["manual"]["overall"] - 2.0) / report["manual"]["overall"], abs=0.1)


def test_unreadable_timing_rows_are_skipped():
    good, bad = store.save_analysis(SAMPLE_RESULT), store.save_analysis(SAMPLE_RESULT)
    set_decided_at(good, "2026-12-10T12:00:00")
    set_decided_at(bad, "garbage")
    assert store.mttr_report()["assisted"]["count"] == 1


def test_minimal_result_without_optional_parts():
    analysis_id = store.save_analysis({"ticket": {"title": "t"}, "classification": {}, "outcome": "needs_human_review"})
    record = store.get_analysis(analysis_id)
    assert record["similar"] == [] and record["recommendation"] is None and record["evidence"] == []
    assert record["timestamps"]["created_at"] is not None
