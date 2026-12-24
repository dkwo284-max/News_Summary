"""집값 지도의 모양 파일이 자료 파일과 같은 곳을 가리키는지 (이름이 어긋나면 그 칸이 빈칸으로 나옴)."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "web" / "public" / "data"
read = lambda n: json.loads((DATA / n).read_text(encoding="utf-8"))  # noqa: E731


def test_korean_map_covers_every_area():
    d, m = read("seoul-housing.json"), read("kr-shapes.json")
    areas = [g["code"] for g in d["gu"] + d["gg"]]
    assert sorted(a["k"] for a in m["areas"]) == sorted(areas) and len(areas) == 37
    assert all(a["d"].startswith("M") and a["s"] and a["es"] for a in m["areas"])
    assert "CC BY 4.0" in m["credit"]            # 모양 자료의 이용 조건(출처 표시)


def test_new_zealand_maps_match_the_price_file():
    d, m = read("nz-prices.json"), read("nz-shapes.json")
    for part in ("ta", "lb"):
        keys = {a["k"] for a in m[part]["areas"]}
        assert keys == {k for k in d["areas"] if k.startswith(part + ":")}
    assert {"nz", "rg:auckland"} <= d["areas"].keys()
    assert "CC BY" in m["credit"]
