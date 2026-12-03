"""교육 재사용: langchain/19 대화이력관리 cell 18, streamlit/08 Folium 예제."""
from html import escape

import folium
from folium.plugins import MarkerCluster
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

DAY_COLORS = ["#087f8c", "#d67b19", "#7453a5", "#c24b69", "#427d37", "#3569aa", "#956046"]
DAY_MARKER_COLORS = ["cadetblue", "orange", "purple", "pink", "green", "blue", "beige"]


def make_map(places: pd.DataFrame, *, itinerary=False, origin: pd.Series | None = None) -> folium.Map:
    data = places.dropna(subset=["mapy", "mapx"])
    data = data[data.mapy.between(33, 39) & data.mapx.between(124, 132)]
    m = folium.Map(location=[34.95, 126.95], zoom_start=9, tiles="OpenStreetMap", control_scale=True)
    # 교육에서 사용한 Folium의 내장 플러그인. 화면상 가까운 마커를 묶고 확대 시 분리.
    # 같은 좌표는 최대 확대에서도 클릭하면 펼쳐 확인할 수 있다.
    markers = MarkerCluster(name="관광지", options={
        "maxClusterRadius": 55,
        "zoomToBoundsOnClick": True,
        "spiderfyOnMaxZoom": True,
        "showCoverageOnHover": False,
        "chunkedLoading": True,
    }).add_to(m)
    bounds = []
    if origin is not None:
        bounds.append([float(origin.mapy), float(origin.mapx)])
        folium.Marker(bounds[-1], tooltip="기준: " + escape(str(origin.title)),
                      icon=folium.Icon(color="red", icon="star")).add_to(m)
    for _, row in data.iterrows():
        latlon = [float(row.mapy), float(row.mapx)]
        bounds.append(latlon)
        title = str(row["관광지"] if itinerary else row["title"])
        address = str(row["주소"] if itinerary else row["addr1"])
        day = int(row["일차"]) if itinerary else 1
        label = f"{day}일차 {int(row['순서'])}. {title}" if itinerary else title
        if "distance_km" in row:
            label += f" · 직선 {row.distance_km:.2f}km"
        # MarkerCluster는 점 마커용이므로 CircleMarker 대신 교육의 Marker를 사용.
        folium.Marker(latlon, icon=folium.Icon(color=DAY_MARKER_COLORS[(day - 1) % len(DAY_MARKER_COLORS)], icon="info-sign"),
                      tooltip=escape(label), popup=folium.Popup(
                          f"<b>{escape(label)}</b><br>{escape(address)}", max_width=320)).add_to(markers)
    if itinerary and not data.empty:
        for day, group in data.groupby("일차", sort=True):
            if len(group) > 1:
                folium.PolyLine(group[["mapy", "mapx"]].values.tolist(),
                                color=DAY_COLORS[(int(day) - 1) % len(DAY_COLORS)],
                                weight=3, dash_array="7 9", tooltip="방문 순서 연결선 · 도로 경로 아님").add_to(m)
    if len(bounds) == 1:
        m.location = bounds[0]
        m.options["zoom"] = 12
    elif bounds:
        m.fit_bounds(bounds, padding=(30, 30), max_zoom=13)
    return m


def show_map(places: pd.DataFrame, key: str, *, itinerary=False, origin=None):
    m = make_map(places, itinerary=itinerary, origin=origin)
    # 예제의 returned_objects=[] 유지: 지도 이동이 Python 전체 재실행을 일으키지 않음.
    st_folium(m, key=key, height=480, returned_objects=[], use_container_width=True)
    st.caption("숫자는 묶인 관광지 수입니다. 숫자를 누르거나 지도를 확대하면 개별 위치가 펼쳐집니다.")
