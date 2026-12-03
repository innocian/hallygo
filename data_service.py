"""교육 재사용: streamlit/08, langchain/21.tour_agent의 CSV 검색·거리 계산.

보완: 바이트 해시 기반 캐시 무효화, 주소 정규화, 좌표 검증, 세부 분류.
"""
from __future__ import annotations

import hashlib
import io
import math
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "data" / "전남.csv"
CATEGORY_NAMES = {
    "A0101": "자연·풍경", "A0102": "생태·휴양", "A0201": "역사·문화",
    "A0202": "휴식·공원", "A0203": "체험·마을", "A0204": "산업·이색",
    "A0205": "건축·전망",
}


@st.cache_data(ttl=3600, max_entries=4, show_spinner=False)
def parse_data(payload: bytes, revision: str) -> pd.DataFrame:
    # 원본 예제: pd.read_csv + @st.cache_data. payload/revision 모두 캐시 키에 포함.
    df = pd.read_csv(io.BytesIO(payload), encoding="utf-8-sig", dtype={"contentid": str})
    required = {"contentid", "title", "addr1", "mapx", "mapy", "cat2"}
    if not required.issubset(df.columns):
        raise ValueError("CSV 필수 열이 없습니다: " + ", ".join(sorted(required - set(df.columns))))
    df = df.dropna(subset=["contentid", "title"]).drop_duplicates("contentid").copy()
    for col in ["addr1", "firstimage", "tel", "cat2"]:
        if col not in df:
            df[col] = ""
        df[col] = df[col].astype("string").fillna("")
    # 교육 통계 예제의 정규식은 현재 CSV 주소 접두어를 처리하지 못해 보완.
    region = df["addr1"].str.extract(
        r"(?:전남광주통합특별시|전라남도|전남)\s+(\S+?)(?:\s|$)"
    )[0]
    df["in_scope"] = region.notna()
    df["region"] = region.fillna("전남 외 지역")
    df["category"] = df["cat2"].map(CATEGORY_NAMES).fillna("기타 관광지")
    df["mapx"] = pd.to_numeric(df["mapx"], errors="coerce")
    df["mapy"] = pd.to_numeric(df["mapy"], errors="coerce")
    df["has_coords"] = df.mapx.between(124, 132) & df.mapy.between(33, 39)
    return df.reset_index(drop=True)


def load_data(path: Path = DATA_PATH) -> tuple[pd.DataFrame, str]:
    # 약 200KB 파일을 읽어 해시. 이름/수정시각이 같아도 내용 변경을 감지한다.
    payload = path.read_bytes()
    revision = hashlib.sha256(payload).hexdigest()
    return parse_data(payload, revision), revision


def search_places(df: pd.DataFrame, region="전체", category="전체", keyword="") -> pd.DataFrame:
    data = df[df.in_scope] if "in_scope" in df else df
    if region != "전체":
        data = data[data.region.eq(region)]
    if category != "전체":
        data = data[data.category.eq(category)]
    if keyword.strip():
        # 교육 tour_search의 regex=False를 유지: 입력을 정규식으로 해석하지 않는다.
        mask = data.title.str.contains(keyword.strip(), case=False, na=False, regex=False)
        mask |= data.addr1.str.contains(keyword.strip(), case=False, na=False, regex=False)
        data = data[mask]
    return data.copy()


def distances_from(df: pd.DataFrame, lat: float, lon: float) -> pd.Series:
    # langchain/21.tour_agent.ipynb nearby_tour의 Haversine 계산 재사용.
    lat1 = math.radians(float(lat))
    lat2 = df.mapy.map(math.radians)
    dlat = lat2 - lat1
    dlon = (df.mapx - float(lon)).map(math.radians)
    a = (dlat / 2).map(math.sin) ** 2 + math.cos(lat1) * lat2.map(math.cos) * (dlon / 2).map(math.sin) ** 2
    return 6371 * 2 * a.clip(0, 1).map(lambda value: math.asin(math.sqrt(value)))


def nearby_places(df: pd.DataFrame, place_id: str, count=5, radius_km=50.0) -> pd.DataFrame:
    origin = df[df.contentid.eq(str(place_id)) & df.has_coords]
    candidates = df[df.has_coords & ~df.contentid.eq(str(place_id)) & df.in_scope].copy()
    if origin.empty:
        return candidates.head(0).assign(distance_km=pd.Series(dtype=float))
    p = origin.iloc[0]
    candidates["distance_km"] = distances_from(candidates, p.mapy, p.mapx)
    return candidates[candidates.distance_km.le(float(radius_km))].nsmallest(int(count), "distance_km")


def itinerary_candidates(df: pd.DataFrame, region: str, category: str, limit: int) -> pd.DataFrame:
    data = search_places(df, region, category)
    data = data[data.has_coords].sort_values("title").copy()
    if data.empty:
        return data
    # 단순 head()의 가나다 편향과 넓게 흩어진 후보를 줄이는 보완 코드.
    # 지역 중앙에 가까운 지점을 시작으로 가까운 장소부터 연결. 최적 경로 보장은 없음.
    center = distances_from(data, data.mapy.median(), data.mapx.median())
    current = data.loc[center.idxmin()]
    ordered = []
    while len(ordered) < min(int(limit), len(data)):
        ordered.append(current.contentid)
        remaining = data[~data.contentid.isin(ordered)]
        if remaining.empty:
            break
        current = remaining.loc[distances_from(remaining, current.mapy, current.mapx).idxmin()]
    return data.set_index("contentid", drop=False).loc[ordered].reset_index(drop=True)
