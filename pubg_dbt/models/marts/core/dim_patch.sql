-- Grain: 게임 패치 버전 1건 (적용일 전후 14일 비교 경계 UTC 명시)
SELECT
    version,
    pc_live_date::date AS pc_live_date,
    note,
    ((pc_live_date::date - 14)::timestamp AT TIME ZONE 'UTC') AS before_start_utc,
    (pc_live_date::date::timestamp AT TIME ZONE 'UTC') AS before_end_utc,
    ((pc_live_date::date + 1)::timestamp AT TIME ZONE 'UTC') AS after_start_utc,
    ((pc_live_date::date + 15)::timestamp AT TIME ZONE 'UTC') AS after_end_utc
FROM {{ ref('game_patches') }}
