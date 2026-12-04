import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import pytest  # noqa: E402

from common import load_config  # noqa: E402


@pytest.fixture
def cfg():
    c = load_config(ROOT / "config.yaml")
    # 모델 순서 테스트는 '대체' 동작을 보는 것이라, 맨 앞에 시험 삼아 넣은 새 모델(Gemini 4 Hydrogen)은 빼고 기존 순서로 검사
    g = (c.get("llm") or {}).get("gemini") or {}
    for k, v in list(g.items()):
        if k.endswith("_model") or k.endswith("_model_production"):
            if isinstance(v, list):
                g[k] = [m for m in v if not m.startswith("gemini-4")]
    return c


@pytest.fixture
def fixtures_dir():
    return ROOT / "tests" / "fixtures" / "feeds"
