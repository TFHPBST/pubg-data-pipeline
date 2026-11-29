-- 보정 매치당 킬 (53일차)
-- 대상: 5경기 이상 플레이어 (1경기짜리가 전체의 약 92%라 판단 근거 부족)
-- 보정: 전체 평균 실력의 가상 경기 m = 10판을 더함 (평균을 믿으려면 약 10경기가 필요하다는 가정)
-- 민감도: m = 5, 20에서도 상위에 남는지 함께 확인할 것
WITH prior AS (
    SELECT sum(human_kills)::numeric / sum(matches_played) AS kpm
    FROM player_stats
)
SELECT 'p_' || left(md5(account_id), 8) AS player,
       matches_played,
       human_kills,
       kills_per_match,
       round((human_kills + 5  * prior.kpm) / (matches_played + 5), 2)  AS adj_kpm_m5,
       round((human_kills + 10 * prior.kpm) / (matches_played + 10), 2) AS adj_kpm_m10,
       round((human_kills + 20 * prior.kpm) / (matches_played + 20), 2) AS adj_kpm_m20
FROM player_stats, prior
WHERE matches_played >= 5
ORDER BY adj_kpm_m10 DESC;