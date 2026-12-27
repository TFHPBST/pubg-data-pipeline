-- PUBG 매치 데이터 스키마
-- 적재 순서: matches -> participants -> kills

CREATE TABLE IF NOT EXISTS matches (
    match_id    TEXT PRIMARY KEY,
    game_mode   TEXT NOT NULL,
    map_name    TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS participants (
    match_id         TEXT NOT NULL REFERENCES matches (match_id),
    account_id       TEXT NOT NULL,
    player_name      TEXT NOT NULL,
    kills            INTEGER NOT NULL CHECK (kills >= 0),
    headshot_kills   INTEGER NOT NULL CHECK (headshot_kills >= 0),
    damage_dealt     NUMERIC NOT NULL CHECK (damage_dealt >= 0),
    longest_kill_m   NUMERIC NOT NULL CHECK (longest_kill_m >= 0),
    time_survived_s  NUMERIC CHECK (time_survived_s >= 0),
    win_place        INTEGER NOT NULL CHECK (win_place >= 1),
    is_bot           BOOLEAN GENERATED ALWAYS AS (account_id LIKE 'ai.%') STORED,
    PRIMARY KEY (match_id, account_id),
    CHECK (headshot_kills <= kills)
);

CREATE TABLE IF NOT EXISTS kills (
    match_id     TEXT NOT NULL,
    event_time   TIMESTAMPTZ NOT NULL,
    killer       TEXT NOT NULL,
    victim       TEXT NOT NULL,
    weapon       TEXT NOT NULL,
    distance_m   NUMERIC CHECK (distance_m >= 0),
    is_headshot  BOOLEAN NOT NULL,
    knocker      TEXT,
    finisher     TEXT,
    kill_type    TEXT GENERATED ALWAYS AS (
                     CASE
                         WHEN knocker IS NULL THEN 'direct'
                         WHEN knocker = killer THEN 'knocked'
                         ELSE 'finished'
                     END
                 ) STORED,
    PRIMARY KEY (match_id, victim, event_time),
    FOREIGN KEY (match_id, killer) REFERENCES participants (match_id, account_id),
    FOREIGN KEY (match_id, victim) REFERENCES participants (match_id, account_id)
);

-- 수집할 플레이어 대기열
CREATE TABLE IF NOT EXISTS player_queue (
    account_id         TEXT PRIMARY KEY CHECK (account_id LIKE 'account.%'),
    status             TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'done', 'failed')),
    added_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_collected_at  TIMESTAMPTZ,
    attempts           INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_error         TEXT
);


-- 총기 명중
CREATE TABLE IF NOT EXISTS gun_hits (
    match_id      TEXT    NOT NULL REFERENCES matches(match_id),
    event_index   INTEGER NOT NULL CHECK (event_index >= 0),
    event_time    TIMESTAMPTZ NOT NULL,
    attack_id     BIGINT  NOT NULL,
    attacker      TEXT    NOT NULL,
    victim        TEXT    NOT NULL,
    weapon        TEXT    NOT NULL,
    body_part     TEXT    NOT NULL
                  CHECK (body_part IN ('HeadShot', 'TorsoShot', 'ArmShot', 'PelvisShot', 'LegShot', 'NonSpecific')),
    damage        NUMERIC NOT NULL CHECK (damage >= 0),
    victim_dbno   BOOLEAN NOT NULL,
    through_wall  BOOLEAN NOT NULL,
    PRIMARY KEY (match_id, event_index),
    FOREIGN KEY (match_id, attacker) REFERENCES participants(match_id, account_id),
    FOREIGN KEY (match_id, victim)   REFERENCES participants(match_id, account_id)
);

-- 패치 목록 (PC 적용일 기준, 시드 데이터는 analysis/patch_seeds.sql)
CREATE TABLE IF NOT EXISTS game_patches (
    version      TEXT PRIMARY KEY,
    pc_live_date DATE NOT NULL,
    note         TEXT
);

-- 증분 적재 메타데이터: 경기별 processed 파일 콘텐츠 해시와 파일 서명(size:mtime_ns)
CREATE TABLE IF NOT EXISTS loaded_matches (
    match_id     TEXT PRIMARY KEY REFERENCES matches (match_id),
    content_hash TEXT NOT NULL,
    file_sig     TEXT,
    loaded_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 기존 DB 마이그레이션 호환
ALTER TABLE loaded_matches ADD COLUMN IF NOT EXISTS file_sig TEXT;