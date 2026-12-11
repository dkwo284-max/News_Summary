import json
from pathlib import Path

from usage import record, used_today


def test_record_accumulates_per_day(cfg, tmp_path):
    record(tmp_path, "2026-10-29", 6, cfg)
    record(tmp_path, "2026-10-29", 2, cfg)
    record(tmp_path, "2026-10-30", 5, cfg)
    assert used_today(tmp_path, "2026-10-29") == 8 and used_today(tmp_path, "2026-10-30") == 5
    d = json.loads((tmp_path / "ai-usage.json").read_text())
    assert d["days"]["2026-10-29"] == {"requests": 8, "runs": 2, "by": {"manual": 8}} and d["cap"] == cfg["llm"]["guaranteed"] == 7


def test_forced_rerun_not_blocked_by_daily_use(cfg, tmp_path, monkeypatch):
    # 하루 한도 없음(2026-12-11~): 오늘 이미 많이 썼어도 --force 재실행은 수집 단계로 넘어간다
    import pytest

    import main as main_mod
    data = tmp_path / "web" / "public" / "data"
    data.mkdir(parents=True)
    (data / "2026-10-29.json").write_text("{}")
    record(data, "2026-10-29", 30, cfg)
    monkeypatch.setattr(main_mod, "ROOT", tmp_path)

    class Reached(Exception):
        pass

    def stop(*a, **k):
        raise Reached
    monkeypatch.setattr("fetch.fetch_all", stop)
    cfg_path = str(Path(__file__).resolve().parent.parent / "config.yaml")
    with pytest.raises(Reached):
        main_mod.main(["--config", cfg_path, "--force", "--now", "2026-10-29T08:00:00+13:00"])
