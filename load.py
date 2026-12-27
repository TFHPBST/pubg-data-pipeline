import hashlib
import json
import os
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent
SQL_FILES = [
    BASE_DIR / "schema.sql",
    BASE_DIR / "analysis" / "patch_seeds.sql",
    BASE_DIR / "analysis" / "player_stats.sql",
    BASE_DIR / "analysis" / "weapon_meta.sql",
]


def apply_sql_files(cur, paths=SQL_FILES):
    for path in paths:
        cur.execute(path.read_text(encoding="utf-8"))
    return len(paths)


def get_conninfo():
    load_dotenv()
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return (
        f"host={host} port={port} "
        f"dbname={os.environ['POSTGRES_DB']} "
        f"user={os.environ['POSTGRES_USER']} "
        f"password={os.environ['POSTGRES_PASSWORD']}"
    )


def _iter_paths(prefix, suffix, match_ids=None, processed_dir="processed"):
    base = Path(processed_dir)
    if match_ids is None:
        return sorted(base.glob(f"{prefix}_*{suffix}"))
    return [p for mid in match_ids if (p := base / f"{prefix}_{mid}{suffix}").exists()]


def _copy_upsert(cur, temp_table, temp_ddl, cols, rows_iter, insert_sql):
    cur.execute(f"CREATE TEMP TABLE IF NOT EXISTS {temp_table} ({temp_ddl}) ON COMMIT DROP")
    cur.execute(f"TRUNCATE {temp_table}")
    count = 0
    with cur.copy(f"COPY {temp_table} ({cols}) FROM STDIN") as copy:
        for row in rows_iter:
            copy.write_row(row)
            count += 1
    if count == 0:
        return 0
    cur.execute(insert_sql)
    return count


def _match_files(match_id, processed_dir="processed"):
    base = Path(processed_dir)
    return [
        base / f"match_{match_id}.json",
        base / f"participants_{match_id}.jsonl",
        base / f"kills_{match_id}.jsonl",
        base / f"gun_hits_{match_id}.jsonl",
    ]


def match_file_sig(match_id, processed_dir="processed"):
    """파일 내용을 읽지 않고 존재 여부·크기·수정 시각만으로 빠른 서명을 만든다."""
    parts = []
    for path in _match_files(match_id, processed_dir):
        if path.exists():
            st = path.stat()
            parts.append(f"{path.name}:{st.st_size}:{st.st_mtime_ns}")
        else:
            parts.append(f"{path.name}:MISSING")
    return "|".join(parts)


def match_content_hash(match_id, processed_dir="processed"):
    """경기별 processed 파일 4종의 내용과 존재 여부로 SHA-256 해시를 계산한다."""
    digest = hashlib.sha256()
    for path in _match_files(match_id, processed_dir):
        digest.update(path.name.encode("utf-8"))
        if path.exists():
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    digest.update(chunk)
        else:
            digest.update(b"<MISSING>")
    return digest.hexdigest()


def load_matches(cur, match_ids=None, processed_dir="processed"):
    def rows():
        for path in _iter_paths("match", ".json", match_ids, processed_dir):
            with open(path, encoding="utf-8") as f:
                m = json.load(f)
            yield (m["match_id"], m["game_mode"], m["map_name"], m["created_at"])

    return _copy_upsert(
        cur,
        "_stg_matches",
        "match_id TEXT, game_mode TEXT, map_name TEXT, created_at TIMESTAMPTZ",
        "match_id, game_mode, map_name, created_at",
        rows(),
        """
        INSERT INTO matches (match_id, game_mode, map_name, created_at)
        SELECT match_id, game_mode, map_name, created_at FROM _stg_matches
        ON CONFLICT (match_id) DO UPDATE SET
            game_mode = EXCLUDED.game_mode,
            map_name = EXCLUDED.map_name,
            created_at = EXCLUDED.created_at
        """,
    )


def load_participants(cur, match_ids=None, processed_dir="processed"):
    def rows():
        for path in _iter_paths("participants", ".jsonl", match_ids, processed_dir):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    p = json.loads(line)
                    yield (
                        p["match_id"],
                        p["account_id"],
                        p["player_name"],
                        p["kills"],
                        p["headshot_kills"],
                        p["damage_dealt"],
                        p["longest_kill"],
                        p["time_survived"],
                        p["win_place"],
                    )

    cols = (
        "match_id, account_id, player_name, kills, headshot_kills, "
        "damage_dealt, longest_kill_m, time_survived_s, win_place"
    )
    ddl = (
        "match_id TEXT, account_id TEXT, player_name TEXT, kills INTEGER, headshot_kills INTEGER, "
        "damage_dealt NUMERIC, longest_kill_m NUMERIC, time_survived_s NUMERIC, win_place INTEGER"
    )
    return _copy_upsert(
        cur,
        "_stg_participants",
        ddl,
        cols,
        rows(),
        f"""
        INSERT INTO participants ({cols})
        SELECT {cols} FROM _stg_participants
        ON CONFLICT (match_id, account_id) DO UPDATE SET
            player_name = EXCLUDED.player_name,
            kills = EXCLUDED.kills,
            headshot_kills = EXCLUDED.headshot_kills,
            damage_dealt = EXCLUDED.damage_dealt,
            longest_kill_m = EXCLUDED.longest_kill_m,
            time_survived_s = EXCLUDED.time_survived_s,
            win_place = EXCLUDED.win_place
        """,
    )


def load_kills(cur, match_ids=None, processed_dir="processed"):
    def rows():
        for path in _iter_paths("kills", ".jsonl", match_ids, processed_dir):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    k = json.loads(line)
                    yield (
                        k["match_id"],
                        k["time"],
                        k["killer"],
                        k["victim"],
                        k["weapon"],
                        k["distance"],
                        k["is_headshot"],
                        k["knocker"],
                        k["finisher"],
                    )

    cols = "match_id, event_time, killer, victim, weapon, distance_m, is_headshot, knocker, finisher"
    ddl = (
        "match_id TEXT, event_time TIMESTAMPTZ, killer TEXT, victim TEXT, weapon TEXT, "
        "distance_m NUMERIC, is_headshot BOOLEAN, knocker TEXT, finisher TEXT"
    )
    return _copy_upsert(
        cur,
        "_stg_kills",
        ddl,
        cols,
        rows(),
        f"""
        INSERT INTO kills ({cols})
        SELECT {cols} FROM _stg_kills
        ON CONFLICT (match_id, victim, event_time) DO UPDATE SET
            killer = EXCLUDED.killer,
            weapon = EXCLUDED.weapon,
            distance_m = EXCLUDED.distance_m,
            is_headshot = EXCLUDED.is_headshot,
            knocker = EXCLUDED.knocker,
            finisher = EXCLUDED.finisher
        """,
    )


def load_gun_hits(cur, match_ids=None, processed_dir="processed"):
    def rows():
        for path in _iter_paths("gun_hits", ".jsonl", match_ids, processed_dir):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    g = json.loads(line)
                    yield (
                        g["match_id"],
                        g["event_index"],
                        g["time"],
                        g["attack_id"],
                        g["attacker"],
                        g["victim"],
                        g["weapon"],
                        g["body_part"],
                        g["damage"],
                        g["victim_dbno"],
                        g["through_wall"],
                    )

    cols = (
        "match_id, event_index, event_time, attack_id, attacker, victim, "
        "weapon, body_part, damage, victim_dbno, through_wall"
    )
    ddl = (
        "match_id TEXT, event_index INTEGER, event_time TIMESTAMPTZ, attack_id BIGINT, "
        "attacker TEXT, victim TEXT, weapon TEXT, body_part TEXT, damage NUMERIC, "
        "victim_dbno BOOLEAN, through_wall BOOLEAN"
    )
    return _copy_upsert(
        cur,
        "_stg_gun_hits",
        ddl,
        cols,
        rows(),
        f"""
        INSERT INTO gun_hits ({cols})
        SELECT {cols} FROM _stg_gun_hits
        ON CONFLICT (match_id, event_index) DO UPDATE SET
            event_time = EXCLUDED.event_time,
            attack_id = EXCLUDED.attack_id,
            attacker = EXCLUDED.attacker,
            victim = EXCLUDED.victim,
            weapon = EXCLUDED.weapon,
            body_part = EXCLUDED.body_part,
            damage = EXCLUDED.damage,
            victim_dbno = EXCLUDED.victim_dbno,
            through_wall = EXCLUDED.through_wall
        """,
    )


def _fetch_loaded_state(cur):
    cur.execute("SELECT match_id, content_hash, file_sig FROM loaded_matches")
    return {mid: (h, sig) for mid, h, sig in cur.fetchall()}


def _record_loaded_state(cur, items):
    cur.executemany(
        """
        INSERT INTO loaded_matches (match_id, content_hash, file_sig, loaded_at)
        VALUES (%s, %s, %s, now())
        ON CONFLICT (match_id) DO UPDATE SET
            content_hash = EXCLUDED.content_hash,
            file_sig = EXCLUDED.file_sig,
            loaded_at = now()
        """,
        items,
    )


def _update_file_sigs(cur, items):
    cur.executemany(
        "UPDATE loaded_matches SET file_sig = %s WHERE match_id = %s",
        [(sig, mid) for mid, sig in items],
    )


def refresh_materialized_views(cur):
    cur.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY weapon_meta_weekly_mv")


def run_load(full=False, processed_dir="processed", timings=None):
    t = time.monotonic()
    match_ids = sorted(p.stem.removeprefix("match_") for p in Path(processed_dir).glob("match_*.json"))
    sigs = {mid: match_file_sig(mid, processed_dir) for mid in match_ids}
    sig_s = round(time.monotonic() - t, 2)

    apply_sql_s = hash_s = copy_s = refresh_mv_s = 0.0
    hashed_count = 0
    with psycopg.connect(get_conninfo()) as conn:
        with conn.cursor() as cur:
            t = time.monotonic()
            apply_sql_files(cur)
            apply_sql_s = round(time.monotonic() - t, 1)

            existing = {} if full else _fetch_loaded_state(cur)

            # fast-path: 크기·수정 시각(file_sig)이 같으면 SHA-256 재계산과 적재를 모두 건너뜀
            # (동일 틱·동일 크기 변경까지 재검증하려면 --full-load 사용)
            t = time.monotonic()
            to_load = []
            sig_backfill = []
            loaded_items = []
            for mid in match_ids:
                prev = existing.get(mid)
                cur_sig = sigs[mid]
                if not full and prev is not None and prev[1] is not None and prev[1] == cur_sig:
                    continue
                hashed_count += 1
                cur_hash = match_content_hash(mid, processed_dir)
                if not full and prev is not None and prev[0] == cur_hash:
                    sig_backfill.append((mid, cur_sig))
                else:
                    to_load.append(mid)
                    loaded_items.append((mid, cur_hash, cur_sig))
            hash_s = round(time.monotonic() - t, 1)

            if sig_backfill:
                _update_file_sigs(cur, sig_backfill)

            if to_load:
                t = time.monotonic()
                n_matches = load_matches(cur, to_load, processed_dir)
                n_participants = load_participants(cur, to_load, processed_dir)
                n_kills = load_kills(cur, to_load, processed_dir)
                n_gun_hits = load_gun_hits(cur, to_load, processed_dir)
                _record_loaded_state(cur, loaded_items)
                copy_s = round(time.monotonic() - t, 1)

                t = time.monotonic()
                refresh_materialized_views(cur)
                refresh_mv_s = round(time.monotonic() - t, 1)
            else:
                n_matches = n_participants = n_kills = n_gun_hits = 0

    if timings is not None:
        timings.update(
            {
                "sig_s": sig_s,
                "hash_s": hash_s,
                "hashed_matches": hashed_count,
                "apply_sql_s": apply_sql_s,
                "copy_s": copy_s,
                "refresh_mv_s": refresh_mv_s,
            }
        )

    return {
        "matches": n_matches,
        "participants": n_participants,
        "kills": n_kills,
        "gun_hits": n_gun_hits,
        "skipped_matches": len(match_ids) - len(to_load),
    }


if __name__ == "__main__":
    detail = {}
    print(run_load(timings=detail))
    print(f"적재 세부 시간(초): {detail}")
