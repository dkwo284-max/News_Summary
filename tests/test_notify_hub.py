"""텔레그램 알림의 My Hub 요약 줄"""
import json

from notify import hub_digest


def test_hub_digest(tmp_path):
    (tmp_path / "inz-changes.json").write_text(json.dumps({"entries": [
        {"id": "a", "date": "2026-12-02", "label": "비자 처리 기간", "facts": [{"name": "시민권", "before": "6개월", "after": "7개월"}]},
        {"id": "b", "date": "2026-10-01", "label": "오래된 변경", "facts": []}]}), encoding="utf-8")
    data = {
        "https://dkwo284-max.github.io/FX_Radar/data/fx.json": {"pairs": {"KRW": {"last": 845.123}}, "signal": {"to_nz": "보통", "to_kr": "유리"}},
        "https://dkwo284-max.github.io/Whale_Radar/data/dashboard.json": {"investors": [{"id": "x", "name": "애크먼"}], "season": {"arrived": [{"id": "x", "filed": "2026-12-06"}]}},
    }
    out = hub_digest({"date": "2026-12-07"}, {"output": {"data_dir": str(tmp_path)}}, fetch=data.get)
    assert out[0] == "🧭 My Hub 요약"
    assert "845.12" in out[1] and "시민권: 6개월 → 7개월" in out[2]
    assert not any("오래된" in x for x in out) and "애크먼" in out[-1]


def test_hub_digest_empty_when_nothing(tmp_path):
    assert hub_digest({"date": "2026-12-07"}, {"output": {"data_dir": str(tmp_path)}}, fetch=lambda u: None) == []
