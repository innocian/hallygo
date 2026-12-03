"""전남 여행 동행. 교육 Streamlit 화면·Folium·Agent 예제를 연결한 로컬 앱."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from ai_service import candidate_json, chat_reply, clear_ai_cache, generate_plan
from data_service import CATEGORY_NAMES, DATA_PATH, ROOT, load_data, nearby_places, parse_data, search_places
from maps import show_map
from planner import export_markdown, local_plan, plan_frame
from settings import get_settings

st.set_page_config(page_title="전남 여행 동행", page_icon=":material/travel_explore:", layout="wide")


def go_nearby(place_id):
    st.session_state.nearby_id = str(place_id)
    st.session_state.view = "주변 관광지"


def go_plan():
    st.session_state.view = "여행 계획"


def open_detail(place_id):
    row = df[df.contentid.eq(place_id)].iloc[0]
    detail_dialog(row)


@st.dialog("관광지 살펴보기", width="large")
def detail_dialog(row):
    st.subheader(row.title)
    st.badge(row.category)
    if row.firstimage.startswith(("http://", "https://")):
        st.image(row.firstimage.replace("http://", "https://", 1))
    st.write(row.addr1)
    if row.tel:
        st.write("연락처: " + row.tel)
    st.caption("제공된 교육 CSV 기준입니다. 운영시간·입장료·시설 정보는 방문 전에 확인하세요.")
    if row.has_coords:
        show_map(pd.DataFrame([row]), "detail_" + row.contentid)
        if st.button("이곳 주변 찾기", key="dialog_nearby"):
            go_nearby(row.contentid)
            st.rerun()
    else:
        st.info("유효한 좌표가 없어 지도와 주변 거리 검색에서 제외된 장소입니다.")


def place_cards(rows, prefix, images=False):
    cols = st.columns(3)
    for index, (_, row) in enumerate(rows.iterrows()):
        with cols[index % 3]:
            with st.container(border=True):
                if images and row.firstimage.startswith(("http://", "https://")):
                    st.image(row.firstimage.replace("http://", "https://", 1))
                st.markdown(f"### {row.title}")
                st.caption(f"{row.region} · {row.category}")
                st.write(row.addr1)
                if "distance_km" in row:
                    st.markdown(f"**직선 {row.distance_km:.2f} km**")
                st.button("상세 보기", key=f"{prefix}_detail_{row.contentid}",
                          on_click=open_detail, args=(row.contentid,), width="stretch")
                st.button("주변 찾기", key=f"{prefix}_near_{row.contentid}", disabled=not row.has_coords,
                          on_click=go_nearby, args=(row.contentid,), width="stretch")


def reset_session():
    st.session_state.messages = []
    st.session_state.session_id = str(uuid.uuid4())


settings = get_settings()
api_key, model, fallback_model = settings.api_key, settings.model, settings.fallback_model
today = datetime.now(ZoneInfo("Asia/Seoul")).date()
defaults = {"session_id": str(uuid.uuid4()), "messages": [], "view": "여행 계획",
            "plan": None, "plan_context": None, "plan_revision": None, "nonce": 0}
for name, value in defaults.items():
    if name not in st.session_state:
        st.session_state[name] = value

st.caption("JEONNAM TRAVEL COMPANION · 전남 여행 동행")
st.title("어디로 떠나볼까요?")
st.write("전남의 명소를 찾고, 나만의 일정을 만들고, 가까운 여행지를 이어보세요.")
try:
    df, revision = load_data()
except (OSError, ValueError, pd.errors.ParserError) as exc:
    st.error("관광 데이터를 읽을 수 없습니다. project/data/전남.csv 파일과 필수 열을 확인하세요.")
    st.stop()

source_count = len(df)
excluded_count = int((~df.in_scope).sum())
df = df[df.in_scope].copy()
regions = sorted(df.region.unique().tolist())
if not regions:
    st.error("제공 CSV에서 전남 지역 관광지를 찾지 못했습니다. 주소 열을 확인해 주세요.")
    st.stop()
categories = ["전체"] + [x for x in CATEGORY_NAMES.values() if x in df.category.values]
credential_version = hashlib.sha256(api_key.encode()).hexdigest()
if st.session_state.get("credential_version") != credential_version:
    # 키 교체·삭제 후 이전 세션 대화가 다른 인증 문맥으로 넘어가지 않게 한다.
    reset_session()
    st.session_state.credential_version = credential_version
if st.session_state.get("data_revision") != revision:
    st.session_state.plan = None
    st.session_state.plan_context = None
    st.session_state.messages = []
    st.session_state.data_revision = revision

with st.sidebar:
    st.header("전남 여행 동행", anchor=False)
    st.caption("관광 데이터로 찾는 나만의 여행")
    st.badge("AI 연결 준비됨" if api_key else "API 키 없이 둘러보기", color="green" if api_key else "blue")
    use_ai = st.toggle("AI로 일정 구성", value=False, disabled=not bool(api_key), key="use_ai")
    st.caption("키 없이도 검색·지도·기본 일정·주변 찾기를 사용할 수 있습니다.")
    images = st.toggle("관광지 사진 표시", value=False,
                       help="제공 CSV의 외부 이미지 주소를 사용합니다. 인터넷 연결이 필요합니다.")
    st.divider()
    st.markdown("**빠른 시작**")
    st.write("① 여행 조건 선택\n\n② 기본 일정 만들기\n\n③ 지도 확인 후 주변 찾기")
    with st.expander("API 키와 모델 설정"):
        st.write("Windows 환경 변수 OPENAI_API_KEY를 자동으로 읽습니다.")
        st.caption(f"키 설정 위치: {settings.key_source} · 키 값은 표시하지 않습니다.")
        st.code(f"OPENAI_MODEL={model}\nOPENAI_FALLBACK_MODEL={fallback_model}", language="text")
        st.caption("기본 모델 실패 시 폴백 모델을 사용합니다. 시스템 환경 변수 등록 후에는 화면을 새로고침하세요.")
    with st.expander("데이터와 캐시"):
        st.write(f"관광지 {len(df):,}곳 · 좌표 유효 {int(df.has_coords.sum()):,}곳")
        st.caption(f"원본 {source_count}건 중 전남 외 주소 {excluded_count}건은 추천에서 제외했습니다. 원본 CSV는 유지합니다.")
        st.caption(f"데이터 버전: {revision[:12]}")
        st.write("CSV 1시간 / AI 응답 30분 / 모델 연결 1시간. 파일 내용이 바뀌면 즉시 새 버전을 사용합니다.")
        st.caption("AI 응답 캐시에는 사용자 세션·전체 대화 문맥·조건·기본/폴백 모델·키·데이터 버전이 포함됩니다. 재시작 시 캐시는 비워집니다.")
        if st.button("캐시 비우고 데이터 다시 읽기", width="stretch"):
            parse_data.clear()
            clear_ai_cache()
            reset_session()
            st.session_state.plan = None
            st.session_state.plan_context = None
            st.rerun()
    st.caption("지도 배경과 관광지 사진은 인터넷 연결이 필요합니다.")

view = st.segmented_control("여행 메뉴", ["여행 계획", "관광지 탐색", "주변 관광지", "가이드와 대화"],
                            key="view", selection_mode="single", required=True, label_visibility="collapsed")

if view == "여행 계획":
    left, right = st.columns([1, 2], gap="large")
    with left:
        st.subheader("이번 여행의 취향", anchor=False)
        saved = st.session_state.plan_context or {}
        saved_region = saved.get("region", "여수시").split(" · ")[0]
        with st.form("trip_form"):
            region = st.selectbox("여행 지역", regions, index=regions.index(saved_region) if saved_region in regions else 0)
            start = st.date_input("출발일", value=datetime.strptime(saved["start"], "%Y-%m-%d").date() if saved.get("start") else today)
            days = st.slider("여행 일수", 1, 7, saved.get("days", 2))
            companions = ["가족과 함께", "친구와 함께", "연인과 함께", "혼자", "부모님과 함께"]
            companion = st.selectbox("누구와 가나요?", companions, index=companions.index(saved.get("companion", companions[0])))
            category = st.selectbox("관심 테마", categories, index=categories.index(saved["category"]) if saved.get("category") in categories else 0)
            per_day = st.slider("하루 방문 관광지 수", 1, 5, saved.get("per_day", 3))
            wishes = st.text_area("추가 요청 (AI 연결 시 반영)", value=saved.get("wishes", ""), placeholder="예: 자연 풍경을 중심으로 여유롭게 둘러보고 싶어요.", max_chars=1000)
            submitted = st.form_submit_button("AI 일정 만들기" if use_ai and api_key else "기본 일정 만들기", type="primary", width="stretch")
        st.caption("기본 일정은 지역·테마·거리 기준으로 구성합니다. 동행·추가 요청에 대한 AI 판단은 키 연결 후 사용할 수 있습니다.")
    with right:
        if submitted:
            context = {"region": region, "start": str(start), "days": days, "companion": companion,
                       "category": category, "per_day": per_day, "wishes": wishes}
            plan = local_plan(df, region, category, days, per_day)
            if use_ai and api_key and any(x["place_ids"] for x in plan["days"]):
                try:
                    with st.spinner("교육의 검색 → 일정 구성 → 검토 흐름으로 여행을 준비하고 있습니다..."):
                        plan = generate_plan(api_key, model, revision, json.dumps(context, ensure_ascii=False),
                                             candidate_json(df, context), st.session_state.session_id, st.session_state.nonce,
                                             fallback_model=fallback_model)
                    st.success("관광지 ID와 중복 여부를 검증한 AI 일정입니다.")
                except Exception:
                    st.warning("기본·폴백 모델에 연결하지 못했거나 일정 검증에 실패했습니다. 기본 일정으로 표시합니다. 키·모델·잔액·연결 상태를 확인하세요.")
            st.session_state.plan = plan
            st.session_state.plan_context = context
            st.session_state.plan_revision = revision
        plan = st.session_state.plan
        if plan:
            context = st.session_state.plan_context
            frame = plan_frame(plan, df, datetime.strptime(context["start"], "%Y-%m-%d").date())
            st.subheader(f"{context['region']}에서 보내는 {context['days']}일", anchor=False)
            st.caption(f"{context['start']} 출발 · {context['companion']} · {context['category']}")
            st.badge("AI 일정" if plan["mode"] == "ai" else "데이터 기반 기본 일정", color="green")
            if plan.get("model_used"):
                st.caption(f"사용 모델: {plan['model_used']}" + (" · 기본 모델 실패로 폴백 사용" if plan.get("fallback_used") else ""))
            if frame.empty:
                st.info("조건에 맞는 좌표가 있는 관광지가 없습니다. 테마나 지역을 변경해 주세요.")
            else:
                show_map(frame, "plan_map_" + hashlib.sha256(frame.to_csv(index=False).encode()).hexdigest()[:12], itinerary=True)
                st.caption("날짜별 색상 · 점선은 방문 순서 연결선입니다. 실제 도로·선박 경로나 이동시간이 아닙니다.")
                for day in range(1, context["days"] + 1):
                    places = frame[frame["일차"].eq(day)]
                    with st.container(border=True):
                        st.markdown(f"**{day}일차**")
                        if places.empty:
                            st.write("조건에 맞는 추가 관광지가 부족합니다.")
                        else:
                            for row in places.to_dict("records"):
                                col1, col2 = st.columns([4, 1])
                                with col1:
                                    st.write(f"{row['순서']}. **{row['관광지']}**")
                                    st.caption(row["주소"])
                                with col2:
                                    st.button("주변 찾기", key="plan_near_" + row["contentid"],
                                              on_click=go_nearby, args=(row["contentid"],))
                if len(frame) < context["days"] * context["per_day"]:
                    st.info("선택 조건의 관광지가 부족해 일부 일차의 방문 수를 줄였습니다.")
                c1, c2 = st.columns(2)
                c1.download_button("일정표 내려받기", export_markdown(frame, context), file_name="전남_여행일정.md", mime="text/markdown", width="stretch")
                c2.download_button("CSV 내려받기", frame.drop(columns=["mapy", "mapx"]).to_csv(index=False).encode("utf-8-sig"),
                                   file_name="전남_여행일정.csv", mime="text/csv", width="stretch")
                if api_key and use_ai and st.button("다음 생성에서 AI 캐시 새로 만들기"):
                    st.session_state.nonce += 1
                    st.info("다음에 AI 일정 만들기를 누르면 기존 응답 캐시를 사용하지 않습니다.")
                st.caption("운영시간·입장료·시설 적합성은 확인되지 않았습니다. 섬 여행은 선박 운항을 따로 확인하세요.")
        else:
            st.subheader("명소를 잇는 나만의 여행", anchor=False)
            st.write("왼쪽에서 여행 조건을 선택하고 일정을 만들어보세요. 지도와 일자별 방문 목록이 여기에 나타납니다.")
            preview = search_places(df, "여수시" if "여수시" in regions else regions[0])
            show_map(preview[preview.has_coords].head(40), "welcome_map")
            st.caption("미리 보는 여행지 · 제공된 CSV의 관광지 위치")

elif view == "관광지 탐색":
    st.subheader("다음 여행의 목적지 찾기", anchor=False)
    with st.form("search_form"):
        a, b, c = st.columns([1, 1, 2])
        find_region = a.selectbox("지역", ["전체"] + regions)
        find_category = b.selectbox("테마", categories)
        keyword = c.text_input("관광지 이름·주소", placeholder="예: 오동도, 순천, 해변")
        search = st.form_submit_button("관광지 검색", type="primary")
    if search or "search_params" not in st.session_state:
        st.session_state.search_params = (find_region, find_category, keyword)
        st.session_state.search_page = 1
    results = search_places(df, *st.session_state.search_params)
    st.caption(f"검색 결과 {len(results):,}곳 · 유효한 좌표가 있는 관광지를 모두 지도에 표시합니다.")
    if results.empty:
        st.info("검색 결과가 없습니다. 다른 지역이나 검색어를 입력해 주세요.")
    else:
        show_map(results[results.has_coords], "search_map_" + hashlib.sha256(str(st.session_state.search_params).encode()).hexdigest()[:12])
        page_count = max(1, (len(results) + 5) // 6)
        st.session_state.search_page = min(st.session_state.get("search_page", 1), page_count)
        page = st.number_input("결과 페이지", min_value=1, max_value=page_count, step=1, key="search_page")
        place_cards(results.iloc[(page - 1) * 6:page * 6], "search", images)

elif view == "주변 관광지":
    st.subheader("마음에 든 장소, 그다음은 어디?", anchor=False)
    coords = df[df.has_coords].sort_values("title")
    a, b, c = st.columns([3, 1, 1])
    ids = coords.contentid.tolist()
    if st.session_state.get("nearby_id") not in ids:
        preferred = coords[coords.title.eq("오동도 등대")]
        st.session_state.nearby_id = preferred.iloc[0].contentid if not preferred.empty else ids[0] if ids else None
    if not ids:
        st.info("유효한 좌표가 있는 관광지가 없습니다.")
        st.stop()
    lookup = coords.set_index("contentid")
    origin_id = a.selectbox("기준 관광지 (이름으로 검색 가능)", ids,
                            format_func=lambda place_id: f"{lookup.loc[place_id, 'title']} · {lookup.loc[place_id, 'region']}", key="nearby_id")
    radius = b.selectbox("반경 (km)", [5, 10, 20, 50, 100], index=2)
    count = c.selectbox("추천 개수", [3, 5, 10], index=1)
    origin = lookup.loc[origin_id]
    nearby = nearby_places(df, origin_id, count, radius)
    show_map(nearby, f"nearby_{origin_id}_{radius}_{count}", origin=origin)
    st.caption("빨간 별: 기준 관광지 · 가까운 순서로 표시 · 모든 거리는 직선거리입니다. 도로·다리·선박 이동 여부는 반영하지 않습니다.")
    if nearby.empty:
        st.info("선택한 반경 안에 관광지가 없습니다. 반경을 넓혀보세요.")
    else:
        place_cards(nearby, "nearby", images)

elif view == "가이드와 대화":
    st.subheader("전남 여행, 함께 생각해요", anchor=False)
    st.write("“오동도에서 가까운 관광지 3곳 알려줘”처럼 질문해보세요. 현재 만든 일정도 대화에 함께 전달됩니다.")
    if not api_key:
        st.info("AI 대화는 API 키 설정 후 사용할 수 있습니다. 지금은 여행 계획·관광지 탐색·주변 관광지를 이용해 주세요.")
    if st.button("대화 새로 시작", on_click=reset_session):
        st.toast("새 대화를 시작했습니다.")
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.write(message["content"])
    prompt = st.chat_input("어떤 전남 여행을 원하시나요?", disabled=not bool(api_key), max_chars=2000)
    if prompt and api_key:
        messages = st.session_state.messages + [{"role": "user", "content": prompt}]
        with st.chat_message("user"):
            st.write(prompt)
        with st.chat_message("assistant"):
            try:
                context = st.session_state.plan_context or {}
                plan = st.session_state.plan
                plan_records = []
                if plan and context:
                    frame = plan_frame(plan, df, datetime.strptime(context["start"], "%Y-%m-%d").date())
                    plan_records = frame[["일차", "순서", "관광지", "주소"]].to_dict("records")
                with st.spinner("제공된 관광 정보를 조회하고 있습니다..."):
                    reply = chat_reply(api_key, model, revision, DATA_PATH.read_bytes(), json.dumps(messages[-20:], ensure_ascii=False),
                                       json.dumps(context, ensure_ascii=False), json.dumps(plan_records, ensure_ascii=False), st.session_state.session_id,
                                       fallback_model=fallback_model)
                st.write(reply["text"])
                model_note = f"사용 모델: {reply['model_used']}" + (" · 기본 모델 실패로 폴백 사용" if reply.get("fallback_used") else "")
                st.caption(model_note)
                if reply.get("updated_plan") and context:
                    st.session_state.plan = reply["updated_plan"]
                    ids = [pid for day in reply["updated_plan"]["days"] for pid in day["place_ids"]]
                    actual_regions = df[df.contentid.isin(ids)].region.drop_duplicates().tolist()
                    st.session_state.plan_context = {**context, "region": " · ".join(actual_regions)}
                    st.success("변경된 일정이 지도에 반영되었습니다.")
                st.session_state.messages = (messages + [{"role": "assistant", "content": reply["text"]}])[-20:]
            except Exception:
                st.warning("기본·폴백 모델에서 AI 응답을 받지 못했습니다. API 키·모델·잔액·인터넷 연결을 확인한 뒤 다시 질문해 주세요.")
    if st.session_state.plan:
        st.button("여행 계획과 지도 보기", on_click=go_plan)
    st.caption("대화는 현재 브라우저 세션의 최근 20개 메시지까지만 유지합니다. 일정 변경은 데이터 ID 검증을 통과한 경우에만 지도에 반영됩니다.")

st.divider()
st.caption("교육 데이터 기반 전남 여행 가이드 · 실제 방문 전 운영정보를 확인하세요.")
