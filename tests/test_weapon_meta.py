import os
from pathlib import Path

import psycopg
import pytest

from load import apply_sql_files, refresh_materialized_views

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# 경기 3개: 44.1(11/4) 전, 후, 그리고 패치 당일
MATCHES = [
    ("m_before", "2026-10-28 12:00+00"),
    ("m_after", "2026-11-10 12:00+00"),
    ("m_day", "2026-11-04 12:00+00"),
]
PEOPLE = ["account.a", "account.b", "ai.x"]

# (match_id, 초, killer, victim, weapon)
KILLS = [
    # 패치 전: LMG 2, AR 2는 집계 대상
    ("m_before", 1, "account.a", "account.b", "WeapM249_C"),
    ("m_before", 2, "account.a", "account.b", "WeapRPD_C"),
    ("m_before", 3, "account.b", "account.a", "WeapAUG_C"),
    ("m_before", 4, "account.b", "account.a", "WeapAUG_C"),
    # 패치 전: 봇이 피해자인 킬, 수류탄 킬은 빠져야 함
    ("m_before", 5, "account.a", "ai.x", "WeapM249_C"),
    ("m_before", 6, "account.a", "account.b", "ProjGrenade_C"),
    # 패치 후
    ("m_after", 1, "account.a", "account.b", "WeapM249_C"),
    ("m_after", 2, "account.b", "account.a", "WeapAUG_C"),
    ("m_after", 3, "account.b", "account.a", "WeapAUG_C"),
    ("m_after", 4, "account.b", "account.a", "WeapAUG_C"),
    # 패치 당일: 빠져야 함
    ("m_day", 1, "account.a", "account.b", "WeapM249_C"),
]

# (match_id, event_index, attacker, victim, weapon, damage)
HITS = [
    ("m_before", 1, "account.a", "account.b", "WeapM249_C", 10),
    ("m_before", 2, "account.b", "account.a", "WeapAUG_C", 10),
    # AI가 쏜 명중과 피해량 0인 명중(기절 상태 사격)은 빠져야 함
    ("m_before", 3, "ai.x", "account.a", "WeapAUG_C", 10),
    ("m_before", 4, "account.a", "account.b", "WeapM249_C", 0),
]


@pytest.fixture
def cur():
    conninfo = os.environ.get("TEST_DATABASE_URL")
    if not conninfo:
        pytest.skip("TEST_DATABASE_URL이 없어 DB 테스트를 건너뜁니다")

    with psycopg.connect(conninfo) as conn:
        # 안전장치: 이름이 _test로 끝나는 DB에서만 테이블을 지운다
        if not conn.info.dbname.endswith("_test"):
            raise RuntimeError(f"테스트 DB가 아닙니다: {conn.info.dbname}")

        with conn.cursor() as c:
            c.execute(
                "DROP TABLE IF EXISTS gun_hits, kills, participants, loaded_matches, "
                "matches, player_queue, game_patches CASCADE"
            )
            c.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
            insert_sample(c)
            apply_sql_files(c)
            yield c


def insert_sample(c):
    for match_id, created_at in MATCHES:
        c.execute(
            "INSERT INTO matches (match_id, game_mode, map_name, created_at) VALUES (%s, 'squad', 'Baltic_Main', %s)",
            (match_id, created_at),
        )
        for account_id in PEOPLE:
            c.execute(
                """INSERT INTO participants
                   (match_id, account_id, player_name, kills, headshot_kills,
                    damage_dealt, longest_kill_m, time_survived_s, win_place)
                   VALUES (%s, %s, 'someone', 0, 0, 0, 0, 100, 1)""",
                (match_id, account_id),
            )
    for match_id, sec, killer, victim, weapon in KILLS:
        c.execute(
            """INSERT INTO kills (match_id, event_time, killer, victim, weapon, is_headshot)
               VALUES (%s, (SELECT created_at FROM matches WHERE match_id = %s) + make_interval(secs => %s),
                       %s, %s, %s, false)""",
            (match_id, match_id, sec, killer, victim, weapon),
        )
    for match_id, idx, attacker, victim, weapon, damage in HITS:
        c.execute(
            """INSERT INTO gun_hits (match_id, event_index, event_time, attack_id, attacker, victim,
                                     weapon, body_part, damage, victim_dbno, through_wall)
               VALUES (%s, %s, (SELECT created_at FROM matches WHERE match_id = %s), %s, %s, %s,
                       %s, 'TorsoShot', %s, false, false)""",
            (match_id, idx, match_id, idx, attacker, victim, weapon, damage),
        )


def patch_rows(c, version):
    c.execute(
        """SELECT weapon, matches_before, matches_after, kills_before, kills_after,
                  share_before_pct, share_after_pct
           FROM weapon_patch_compare WHERE version = %s ORDER BY weapon""",
        (version,),
    )
    return c.fetchall()


def test_patch_compare_excludes_bots_grenades_and_patch_day(cur):
    rows = {r[0]: r[1:] for r in patch_rows(cur, "44.1")}
    # 봇 대상 킬, 수류탄 킬, 패치 당일 경기가 모두 빠진 결과
    assert set(rows) == {"WeapAUG_C", "WeapM249_C", "WeapRPD_C"}
    assert rows["WeapM249_C"][:4] == (1, 1, 1, 1)
    assert rows["WeapAUG_C"][2:4] == (2, 3)
    assert rows["WeapRPD_C"][2:4] == (1, 0)
    assert float(rows["WeapAUG_C"][4]) == 50.0
    assert float(rows["WeapAUG_C"][5]) == 75.0


def test_weekly_hits_exclude_ai_attacker(cur):
    cur.execute(
        "SELECT weapon, hits FROM weapon_meta_weekly WHERE week_start = '2026-10-26' AND hits > 0 ORDER BY weapon"
    )
    assert cur.fetchall() == [("WeapAUG_C", 1), ("WeapM249_C", 1)]


def test_patch_compare_uses_utc_regardless_of_session_timezone(cur):
    cur.execute("SET TIME ZONE 'Asia/Seoul'")
    rows = {r[0]: r[1:] for r in patch_rows(cur, "44.1")}
    assert rows["WeapAUG_C"][2:4] == (2, 3)
    assert rows["WeapM249_C"][:4] == (1, 1, 1, 1)


def test_weekly_kill_shares_sum_to_100(cur):
    cur.execute("SELECT week_start, sum(kill_share_pct) FROM weapon_meta_weekly WHERE kills > 0 GROUP BY 1")
    for _, total in cur.fetchall():
        assert abs(float(total) - 100.0) < 0.05


def test_apply_twice_gives_same_result(cur):
    before = patch_rows(cur, "44.1")
    apply_sql_files(cur)
    assert patch_rows(cur, "44.1") == before
    cur.execute("SELECT count(*) FROM game_patches")
    assert cur.fetchone()[0] == 2


@pytest.mark.parametrize("view", ["weapon_meta_weekly", "weapon_patch_compare"])
def test_views_do_not_expose_accounts(cur, view):
    cur.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = %s",
        (view,),
    )
    columns = {r[0] for r in cur.fetchall()}
    assert not columns & {"account_id", "killer", "victim", "attacker", "player_name"}


def test_weekly_materialized_view_matches_view_and_refreshes(cur):
    cur.execute("SELECT * FROM weapon_meta_weekly ORDER BY week_start, weapon")
    expected = cur.fetchall()
    cur.execute("SELECT * FROM weapon_meta_weekly_mv ORDER BY week_start, weapon")
    assert cur.fetchall() == expected

    # 새 킬 추가 후 REFRESH MATERIALIZED VIEW CONCURRENTLY로 반영되는지 확인
    cur.execute(
        """INSERT INTO kills (match_id, event_time, killer, victim, weapon, is_headshot)
           VALUES ('m_before', '2026-10-28 12:10+00', 'account.a', 'account.b', 'WeapM249_C', false)"""
    )
    refresh_materialized_views(cur)
    cur.execute("SELECT * FROM weapon_meta_weekly ORDER BY week_start, weapon")
    updated_expected = cur.fetchall()
    cur.execute("SELECT * FROM weapon_meta_weekly_mv ORDER BY week_start, weapon")
    assert cur.fetchall() == updated_expected
