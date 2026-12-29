-- Grain: 공식 배틀로얄 경기 1건
SELECT
    match_id,
    match_created_at,
    match_date_utc,
    week_start_utc,
    game_mode,
    map_name,
    CASE map_name
        WHEN 'Baltic_Main' THEN '에란겔'
        WHEN 'Erangel_Main' THEN '에란겔'
        WHEN 'Desert_Main' THEN '미라마'
        WHEN 'Savage_Main' THEN '사녹'
        WHEN 'Tiger_Main' THEN '태이고'
        WHEN 'Kiki_Main' THEN '데스턴'
        WHEN 'Neon_Main' THEN '론도'
        WHEN 'DihorOtok_Main' THEN '비켄디'
        WHEN 'Summerland_Main' THEN '카라킨'
        WHEN 'Chimera_Main' THEN '파라모'
        ELSE map_name
    END AS map_name_ko,
    -- 2026-11-23 대기열 수집 확장 전후 표본 구분용 플래그 (Tableau 필터 직결)
    CASE
        WHEN match_date_utc < DATE '2026-11-23' THEN 'pre_queue'
        ELSE 'post_queue'
    END AS collection_era
FROM {{ ref('stg_matches') }}
