"""키 없는 발표용 일정 및 교육 LangGraph에서 사용하는 공통 검증."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pandas as pd

from data_service import itinerary_candidates


def local_plan(df: pd.DataFrame, region: str, category: str, days: int, per_day: int) -> dict:
    candidates = itinerary_candidates(df, region, category, days * per_day)
    ids = candidates.contentid.tolist()
    return {
        "days": [{"day": n + 1, "place_ids": ids[n * per_day:(n + 1) * per_day]}
                 for n in range(days)],
        "mode": "local",
    }


def validate_plan(plan: dict, allowed_ids: set[str], days: int, per_day: int) -> list[str]:
    errors = []
    rows = plan.get("days", [])
    if len(rows) != days or [row.get("day") for row in rows] != list(range(1, days + 1)):
        errors.append("요청한 일수와 일차가 일치해야 합니다.")
    seen = set()
    for row in rows:
        ids = row.get("place_ids", [])
        if len(ids) > per_day:
            errors.append("하루 방문 수를 초과했습니다.")
        for place_id in ids:
            if place_id not in allowed_ids:
                errors.append("데이터에 없는 관광지가 포함되었습니다.")
            if place_id in seen:
                errors.append("같은 관광지가 중복되었습니다.")
            seen.add(place_id)
    expected = min(len(allowed_ids), days * per_day)
    if len(seen) != expected:
        errors.append("조회된 후보 수에 맞춰 방문지를 배정해야 합니다.")
    return list(dict.fromkeys(errors))


def plan_frame(plan: dict, df: pd.DataFrame, start: date) -> pd.DataFrame:
    index = df.set_index("contentid")
    rows = []
    for day in plan["days"]:
        for seq, place_id in enumerate(day["place_ids"], 1):
            if place_id not in index.index:
                continue
            p = index.loc[place_id]
            rows.append({"일차": day["day"], "날짜": str(start + timedelta(days=day["day"] - 1)),
                         "순서": seq, "관광지": p.title, "주소": p.addr1,
                         "테마": p.category, "contentid": place_id,
                         "mapy": p.mapy, "mapx": p.mapx})
    return pd.DataFrame(rows, columns=["일차", "날짜", "순서", "관광지", "주소", "테마", "contentid", "mapy", "mapx"])


def export_markdown(frame: pd.DataFrame, context: dict) -> str:
    text = [f"# {context['region']} 여행 일정", "",
            f"출발: {context['start']} · 동행: {context['companion']} · 테마: {context['category']}", ""]
    for day in range(1, context["days"] + 1):
        text += [f"## {day}일차", ""]
        rows = frame[frame["일차"].eq(day)]
        text += [f"{r['순서']}. {r['관광지']} — {r['주소']}" for r in rows.to_dict("records")]
        if rows.empty:
            text += ["조건에 맞는 추가 관광지가 부족합니다."]
        text += [""]
    text += ["제공된 교육 CSV를 기반으로 한 일정 초안입니다.",
             "도로 이동시간·운영시간·입장료·무장애 시설은 확인되지 않았습니다.",
             "섬·해안 방문 시 선박 운항과 실제 이동 가능 여부를 별도로 확인하세요."]
    return "\n".join(text)
