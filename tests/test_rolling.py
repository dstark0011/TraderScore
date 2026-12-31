from traderscore import MODEL_VERSION
from traderscore.rolling import movement

TODAY = "2026-12-31"
TICKERS = [f"T{i:02d}" for i in range(1, 61)]          # T01 is rank 1


def snap(date, order, provisional=False, model=MODEL_VERSION):
    return {"schema": 1, "date": date, "model_version": model, "provisional": provisional,
            "scored": 600, "top": [[t, 90.0 - i] for i, t in enumerate(order[:50])]}


def test_first_run():
    got = movement(TICKERS, [], TODAY)
    assert got["previous_run"] is None and got["left"] == []
    assert len(got["moves"]) == 10
    assert got["moves"]["T01"] == {"status": "first", "delta": None, "previous_rank": None,
                                   "days_in_top10": None, "first_seen": None}


def test_provisional_today_is_first():
    got = movement(TICKERS, [snap("2026-12-30", TICKERS)], TODAY, provisional=True)
    assert got["moves"]["T01"]["status"] == "first" and got["left"] == []
    assert got["previous_run"] is None


def test_new_up_down_same_and_left():
    # yesterday: T03 first, T01 second, T02 third, T04..T09, then T11 tenth; T10 was 30th.
    yesterday = ["T03", "T01", "T02"] + TICKERS[3:9] + ["T11"] + TICKERS[11:29] + ["T10"]
    today = TICKERS[:10] + ["T12", "T13", "T14", "T11"] + TICKERS[14:]
    got = movement(today, [snap("2026-12-30", yesterday)], TODAY,
                   names={"T11": "Eleven plc"})
    moves = got["moves"]
    assert got["previous_run"] == "2026-12-30"
    assert moves["T01"] == {"status": "up", "delta": 1, "previous_rank": 2,
                            "days_in_top10": 2, "first_seen": "2026-12-30"}
    assert moves["T02"]["status"] == "up" and moves["T02"]["delta"] == 1
    assert moves["T03"] == {"status": "down", "delta": -2, "previous_rank": 1,
                            "days_in_top10": 2, "first_seen": "2026-12-30"}
    assert moves["T04"]["status"] == "same" and moves["T04"]["delta"] == 0
    assert moves["T10"] == {"status": "new", "delta": None, "previous_rank": 29,
                            "days_in_top10": 1, "first_seen": TODAY}
    assert got["left"] == [{"ticker": "T11", "name": "Eleven plc", "previous_rank": 10,
                            "rank": 14}]


def test_new_without_previous_rank_and_left_now_unscored():
    yesterday = ["GONE"] + TICKERS[1:50]
    got = movement(TICKERS, [snap("2026-12-30", yesterday)], TODAY)
    assert got["moves"]["T01"]["status"] == "new"
    assert got["moves"]["T01"]["previous_rank"] is None
    assert got["left"] == [{"ticker": "GONE", "name": "GONE", "previous_rank": 1, "rank": None}]


def test_streak_across_a_missing_day():
    # No run on the 29th: the streak neither grows nor breaks.
    history = [snap("2026-12-28", TICKERS), snap("2026-12-30", TICKERS),
               snap("2026-12-24", TICKERS)]
    got = movement(TICKERS, history, TODAY)
    assert got["moves"]["T01"]["days_in_top10"] == 4
    assert got["moves"]["T01"]["first_seen"] == "2026-12-24"


def test_streak_breaks_when_out_of_top10():
    out = TICKERS[1:11] + ["T01"] + TICKERS[11:]
    history = [snap("2026-12-28", TICKERS), snap("2026-12-29", out),
               snap("2026-12-30", TICKERS)]
    got = movement(TICKERS, history, TODAY)
    assert got["moves"]["T01"]["days_in_top10"] == 2
    assert got["moves"]["T01"]["first_seen"] == "2026-12-30"
    assert got["moves"]["T02"]["days_in_top10"] == 4


def test_same_day_rerun_is_identical():
    history = [snap("2026-12-29", TICKERS), snap("2026-12-30", list(reversed(TICKERS[:10]))
                                                 + TICKERS[10:])]
    first = movement(TICKERS, history, TODAY)
    again = movement(TICKERS, history + [snap(TODAY, list(reversed(TICKERS)))], TODAY)
    assert again == first
    later = movement(TICKERS, history + [snap("2027-01-04", list(reversed(TICKERS)))], TODAY)
    assert later == first


def test_provisional_and_other_model_snapshots_are_ignored():
    shuffled = list(reversed(TICKERS[:10])) + TICKERS[10:]
    history = [snap("2026-12-28", TICKERS),
               snap("2026-12-29", shuffled, provisional=True),
               snap("2026-12-30", shuffled, model="0.9")]
    got = movement(TICKERS, history, TODAY)
    assert got["previous_run"] == "2026-12-28"
    assert all(m["status"] == "same" for m in got["moves"].values())
    assert got["moves"]["T05"]["days_in_top10"] == 2
    only_bad = movement(TICKERS, history[1:], TODAY)
    assert only_bad["moves"]["T01"]["status"] == "first"


def test_streak_is_capped_at_61_and_uses_60_snapshots():
    history = [snap(f"2026-{m:02d}-{d:02d}", TICKERS) for m in (9, 10, 11) for d in range(1, 29)]
    assert len(history) == 84
    got = movement(TICKERS, history, TODAY)
    assert got["moves"]["T01"]["days_in_top10"] == 61


def test_garbage_history_entries_are_skipped():
    got = movement(TICKERS, [None, {}, {"date": "2026-12-30"}, "x"], TODAY)
    assert got["moves"]["T01"]["status"] == "first"
