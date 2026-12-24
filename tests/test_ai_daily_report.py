import os
from datetime import date
from pathlib import Path

import psycopg
import pytest
import requests

import ai_daily_report as r
from load import apply_sql_files

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

FACTS = {
    "report_date": "2026-12-21",
    "baseline": {"matches": 120, "kills": 1000, "headshot_rate_by_hits_pct": 12.3},
    "current": {"matches": 30, "kills": 400, "headshot_rate_by_hits_pct": 11.8},
    "weapon_changes": [
        {"weapon": "WeapM249_C", "share_before_pct": 10.13, "share_after_pct": 6.3, "diff_pctp": -3.83, "z": -10.1}
    ],
    "patches_in_current": [{"version": "44.1", "pc_live_date": "2026-11-04", "note": "LMG 조정"}],
    "patches_in_baseline": [],
}


# --- 변화 탐지 ---------------------------------------------------------------


def test_detects_big_share_change():
    base = {"WeapM249_C": 100, "WeapAUG_C": 900}
    current = {"WeapM249_C": 30, "WeapAUG_C": 970}
    changes = {c["weapon"]: c for c in r.detect_weapon_changes(base, current)}
    assert changes["WeapM249_C"]["share_before_pct"] == 10.0
    assert changes["WeapM249_C"]["share_after_pct"] == 3.0
    assert changes["WeapM249_C"]["z"] < -3


def test_ignores_small_or_rare_changes():
    # 비중이 거의 같으면 무시
    assert r.detect_weapon_changes({"A": 500, "B": 500}, {"A": 505, "B": 495}) == []
    # 킬 수가 너무 적은 무기는 비중이 크게 달라도 무시
    changes = r.detect_weapon_changes({"Rare": 1, "B": 999}, {"Rare": 10, "B": 990})
    assert all(c["weapon"] != "Rare" for c in changes)


# --- AI 숫자 검증 ------------------------------------------------------------


def test_number_guard_passes_when_numbers_come_from_input():
    text = (
        "M249 킬 비중이 10.13%에서 6.3%로 줄었으며 44.1 패치와 관련 가능성이 있습니다. 최근 30경기로 표본이 작습니다."
    )
    assert r.check_ai_numbers(text, FACTS) == []


def test_number_guard_catches_made_up_numbers():
    text = "M249 킬 비중이 약 38% 줄었습니다."  # 38은 입력에 없는 계산값
    assert r.check_ai_numbers(text, FACTS) == ["38"]


class FakeResponse:
    def __init__(self, code):
        self.status_code = code


def http_error(code):
    return requests.HTTPError(response=FakeResponse(code))


def test_retry_recovers_from_503(monkeypatch):
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) < 3:
            raise http_error(503)
        return "ok"

    monkeypatch.setattr(r, "ask_gemini", flaky)
    waits = []
    assert r.ask_gemini_with_retry("p", "k", "m", sleep=waits.append) == "ok"
    assert waits == [1, 2]


def test_retry_does_not_repeat_400(monkeypatch):
    calls = []

    def bad(*a, **k):
        calls.append(1)
        raise http_error(400)

    monkeypatch.setattr(r, "ask_gemini", bad)
    with pytest.raises(requests.HTTPError):
        r.ask_gemini_with_retry("p", "k", "m", sleep=lambda s: None)
    assert len(calls) == 1


def test_ai_summary_rejected_when_numbers_made_up_twice(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    prompts = []

    def fake(prompt, *a, **k):
        prompts.append(prompt)
        return "LMG가 절반인 50% 줄었습니다."

    monkeypatch.setattr(r, "ask_gemini_with_retry", fake)
    summary, status, rejected = r.ai_summary(FACTS)
    assert summary is None
    assert "50" in status
    assert rejected.startswith("LMG")  # 사람이 볼 수 있게 남김
    assert len(prompts) == 2  # 한 번 더 쓰게 했는지
    assert "입력에 없는 숫자(50)" in prompts[1]


def test_ai_summary_fixed_on_second_try(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    answers = iter(["두 무기(2종)가 바뀌었습니다.", "M249 비중이 10.13%에서 6.3%로 줄었습니다."])
    monkeypatch.setattr(r, "ask_gemini_with_retry", lambda *a, **k: next(answers))
    summary, status, rejected = r.ai_summary(FACTS)
    assert summary.startswith("M249")
    assert "재작성" in status
    assert rejected is None


def test_ai_summary_used_when_numbers_ok(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.setattr(r, "ask_gemini_with_retry", lambda *a, **k: "M249 비중이 10.13%에서 6.3%로 줄었습니다.")
    summary, status, rejected = r.ai_summary(FACTS)
    assert summary.startswith("M249")
    assert "통과" in status
    assert rejected is None


def test_ai_summary_skipped_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    summary, status, _ = r.ai_summary(FACTS)
    assert summary is None
    assert "건너뜀" in status


def test_display_name():
    assert r.display_name("WeapAUG_C") == "AUG"
    assert r.display_name("WeapSCAR-L_C") == "SCAR-L"


def test_prompt_asks_for_daily_rate_and_plain_names():
    prompt = r.build_prompt(FACTS)
    assert "matches_per_day" in prompt
    assert "키 이름" in prompt


def test_prompt_says_match_count_is_collection_volume():
    assert "유저 참여도" in r.build_prompt(FACTS)


def test_prompt_has_no_account_ids():
    prompt = r.build_prompt(FACTS)
    assert "account." not in prompt
    assert "ai." not in prompt


# --- DB에서 실제로 숫자를 뽑는지 ----------------------------------------------


@pytest.fixture
def cur():
    conninfo = os.environ.get("TEST_DATABASE_URL")
    if not conninfo:
        pytest.skip("TEST_DATABASE_URL이 없어 DB 테스트를 건너뜁니다")
    with psycopg.connect(conninfo) as conn:
        if not conn.info.dbname.endswith("_test"):
            raise RuntimeError(f"테스트 DB가 아닙니다: {conn.info.dbname}")
        with conn.cursor() as c:
            c.execute(
                "DROP TABLE IF EXISTS gun_hits, kills, participants, loaded_matches, "
                "matches, player_queue, game_patches CASCADE"
            )
            c.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
            apply_sql_files(c)
            insert_sample(c)
            yield c


def insert_sample(c):
    # 기준 기간 경기 1개(LMG 많음), 최근 7일 경기 1개(LMG 거의 없음). 최소 킬 수(30)를 넘도록 넉넉히 넣음
    for mid, ts in [("m_old", "2026-12-01 12:00+00"), ("m_new", "2026-12-18 12:00+00")]:
        c.execute("INSERT INTO matches VALUES (%s, 'squad', 'Baltic_Main', %s)", (mid, ts))
        for acc in ["account.a", "account.b", "ai.x"]:
            c.execute(
                """INSERT INTO participants (match_id, account_id, player_name, kills, headshot_kills,
                   damage_dealt, longest_kill_m, time_survived_s, win_place)
                   VALUES (%s, %s, 'someone', 0, 0, 0, 0, 100, 1)""",
                (mid, acc),
            )
    rows = (
        [("m_old", "WeapM249_C")] * 40
        + [("m_old", "WeapAUG_C")] * 40
        + [("m_new", "WeapAUG_C")] * 80
        + [("m_new", "WeapM249_C")] * 2
    )
    for i, (mid, weapon) in enumerate(rows):
        victim = "account.b" if i % 2 == 0 else "account.a"
        killer = "account.a" if victim == "account.b" else "account.b"
        c.execute(
            """INSERT INTO kills (match_id, event_time, killer, victim, weapon, is_headshot)
               VALUES (%s, (SELECT created_at FROM matches WHERE match_id = %s) + make_interval(secs => %s),
                       %s, %s, %s, false)""",
            (mid, mid, i, killer, victim, weapon),
        )
    # 봇이 피해자인 킬은 빠져야 함
    c.execute(
        """INSERT INTO kills (match_id, event_time, killer, victim, weapon, is_headshot)
           VALUES ('m_new', '2026-12-18 13:00+00', 'account.a', 'ai.x', 'WeapM249_C', false)"""
    )
    # gun_hits: 사람->사람 명중 2건(헤드샷 1건), 봇 피해자 헤드샷 1건(제외), 피해량 0 헤드샷 1건(제외)
    c.executemany(
        """INSERT INTO gun_hits (match_id, event_index, event_time, attack_id, attacker, victim,
                                 weapon, body_part, damage, victim_dbno, through_wall)
           VALUES ('m_new', %s, '2026-12-18 12:00+00', %s, 'account.a', %s,
                   'WeapAUG_C', %s, %s, false, false)""",
        [
            (1, 1, "account.b", "HeadShot", 30),
            (2, 2, "account.b", "TorsoShot", 25),
            (3, 3, "ai.x", "HeadShot", 30),
            (4, 4, "account.b", "HeadShot", 0),
        ],
    )


def test_build_facts_from_db(cur):
    facts = r.build_facts(cur, date(2026, 12, 21))
    assert facts["current"]["matches"] == 1
    assert facts["baseline"]["matches"] == 1
    assert facts["current"]["kills"] == 82
    assert facts["baseline"]["kills"] == 80
    assert facts["current"]["headshot_rate_by_hits_pct"] == 50.0  # 봇 피해자·피해량 0 제외 후 1/2
    m249 = next(c for c in facts["weapon_changes"] if c["weapon"] == "WeapM249_C")
    assert m249["share_before_pct"] == 50.0
    assert m249["diff_pctp"] < 0
    assert facts["current"]["matches_per_day"] == round(1 / 7, 1)
    assert m249["name"] == "M249"
    assert facts["patches_in_current"] == []
    # 11/23 수집 확장일이 기준 기간(11/16~12/13) 안에 있으므로 함께 전달됨
    assert [c["date"] for c in facts["collection_changes"]] == ["2026-11-23"]  # 12/14~12/20에는 패치 없음


def test_fetch_window_uses_kst_boundaries(cur):
    # 2026-12-13 15:00+00 == 2026-12-14 00:00+09 (리포트 기준일 12/21의 최근 7일 시작 경계)
    cur.execute("INSERT INTO matches VALUES ('m_kst_edge', 'squad', 'Baltic_Main', '2026-12-13 15:00+00')")
    facts = r.build_facts(cur, date(2026, 12, 21))
    assert facts["baseline"]["matches"] == 1
    assert facts["current"]["matches"] == 2


def test_main_empty_argv_does_not_read_sys_argv(monkeypatch, tmp_path):
    called = {}

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return FakeCursor()

    def fake_build_facts(cur, end):
        called["end"] = end
        return FACTS | {
            "baseline": {
                "from": "2026-11-16",
                "to": "2026-12-13",
                "days": 28,
                "matches": 0,
                "matches_per_day": 0.0,
                "kills": 0,
                "headshot_rate_by_hits_pct": None,
            },
            "current": {
                "from": "2026-12-14",
                "to": "2026-12-20",
                "days": 7,
                "matches": 0,
                "matches_per_day": 0.0,
                "kills": 0,
                "headshot_rate_by_hits_pct": None,
            },
            "weapon_changes": [],
            "collection_changes": [],
        }

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["ai_daily_report.py", "invalid-date"])
    monkeypatch.setattr(r, "get_conninfo", lambda: "fake")
    monkeypatch.setattr(r.psycopg, "connect", lambda _: FakeConn())
    monkeypatch.setattr(r, "build_facts", fake_build_facts)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert r.main([]) == 0
    assert isinstance(called["end"], date)
