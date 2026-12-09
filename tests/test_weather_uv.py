"""주간 날씨: 요일별 시간대 자외선(uv_hours) 저장"""
import httpx

import extras


def test_fetch_weather_hourly_uv():
    days = [f"2026-12-{9 + i:02d}" for i in range(7)]
    uv = [round(max(0.0, 9 - abs(h - 13) * 1.5), 2) for _ in days for h in range(24)]

    def handler(req: httpx.Request) -> httpx.Response:
        assert "uv_index" in req.url.params["hourly"]
        return httpx.Response(200, json={
            "daily": {"time": days, "temperature_2m_max": [22] * 7, "temperature_2m_min": [14] * 7, "weather_code": [1] * 7,
                      "precipitation_probability_max": [10] * 7, "uv_index_max": [9] * 7, "wind_speed_10m_max": [15] * 7},
            "hourly": {"precipitation_probability": [0] * 168, "uv_index": uv}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        w = extras.fetch_weather(c, {"latitude": -36.8, "longitude": 174.7, "timezone": "Pacific/Auckland"})
    assert len(w["days"]) == 7 and all(len(d["uv_hours"]) == 24 for d in w["days"])
    assert w["days"][0]["uv_hours"][13] == 9 and w["days"][0]["uv_hours"][3] == 0
