-- 패치 목록 초기 데이터 (PC 적용일 기준). 새 패치가 나오면 한 줄 추가
INSERT INTO game_patches (version, pc_live_date, note) VALUES
    ('44.1', '2026-11-04', 'LMG 메타 로테이션 조기 종료: M249·MG3 8월 이전으로 복귀, RPD 조정'),
    ('44.2', '2026-12-02', '연발 석궁 추가, 기존 석궁 강화')
ON CONFLICT (version) DO UPDATE
    SET pc_live_date = EXCLUDED.pc_live_date,
        note         = EXCLUDED.note;
