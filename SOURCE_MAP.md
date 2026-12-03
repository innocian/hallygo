# 교육 소스 재사용 대응표

사용자의 요청에 따라 교육의 Python·Streamlit·pandas·Folium·LangChain·LangGraph를 우선 사용했습니다.
React 등 별도 웹 프레임워크나 외부 지도 SDK를 도입하지 않았습니다. 교육 원본 파일은 수정하지 않았습니다.

| 구현 | 교육 원본 (작업폴더 기준) | 재사용한 핵심 | 필요한 보완 |
| --- | --- | --- | --- |
| 데이터 읽기·화면 | `streamlit/07.전남관광_예시.ipynb`, `streamlit/08.전남지역대시보드만들기.ipynb` cell 24 | `pd.read_csv`, `st.cache_data`, `st.cache_resource`, 카드, 상세 dialog, 유형 표시 | 실행 경로 고정, 파일 해시, 필수 열·좌표 검사, 세부 테마, 전남 외 주소 제외 |
| 지도 | `langchain/19.대화이력관리.ipynb` cell 18, `streamlit/08.전남지역대시보드만들기.ipynb` | `folium.Map`, 좌표 마커, `fit_bounds`, `st_folium`, `returned_objects=[]` | 날짜별 색상과 점선, 기준 위치, 지도 팝업 문자열 HTML escape, 요청에 따른 Folium 내장 MarkerCluster 플러그인 |
| 검색·주변 추천 | `langchain/21.tour_agent.ipynb` cell 1 | `tour_search`, `tour_recommend`, `tour_schedule`, `nearby_tour`, `tour_statistics`, Haversine 공식, `regex=False` | 현재 CSV의 cat2 테마·주소 형식 적용, 반경, 유효 좌표·ID, 등록 통계 구분 |
| AI Agent | `langchain/21.tour_agent.ipynb` cell 1 | `create_agent`, `@tool`, 데이터 없는 장소·시간을 만들지 않는 시스템 지시, 교육 Agent 구성 | 시스템 환경 변수 키 인식, 요청 모델·폴백 설정, 호출 제한, 오류 표시, 검증된 일정 변경 도구 |
| 일정 워크플로 | `langgraph/03.랭그래프(조건).ipynb` cell 8 | `TypedDict`, `StateGraph`, 검색→일정→검토, 재시도 최대 2회 | 자연어 검토 대신 ID·중복·일수·개수의 결정적 검증, Pydantic 구조화 출력 |
| 대화 상태 | `langchain/19.대화이력관리.ipynb` cell 5·7 | UUID 세션 구분, `st.session_state`, `st.chat_input`, `st.chat_message` | 고정 thread_id 제거, 최근 20개 메시지 전달, 현재 일정 포함, 키 변경 시 새 세션 |
| 캐시 | `streamlit/08.전남지역대시보드만들기.ipynb` cell 24, `langchain/19.대화이력관리.ipynb` cell 20, `_etc/performance_opti/성능최적화.ipynb` cell 2 | 데이터·모델 분리 캐시, 같은 AI 호출 결과 재사용 | TTL·개수 제한, 문맥·세션·키·데이터 버전별 캐시 키, 초기화 버튼 |
| 설정·안정성 | `_etc/secret/보안처리및서비스안정화.ipynb` | 키 외부 설정, 주 서비스 실패 시 대체 서비스 개념 | 빈 키로도 실행, API 실패 시 로컬 일정, 키 비노출 |

## 추가 코드가 필요한 부분

- `planner.py`: 교육 Agent는 일정 후보만 조회하며 API 키 없는 완성 일정은 제공하지 않습니다.
  발표 시 키가 없어도 동작하도록 후보를 거리순으로 연결하고 일차에 배정하는 코드를 보완했습니다.
- `ai_service.py`: 교육 LangGraph의 LLM 검토만으로는 허위 ID를 확실히 차단할 수 없어 직접 검증합니다.
  대화로 수정한 결과를 지도에 연결하는 `update_trip_plan` 도구도 추가했습니다.
- 파일 해시와 캐시 문맥: 교육의 기본 데코레이터만으로는 같은 파일명 내용 변경과 사용자별 대화
  문맥을 명시적으로 구분하지 않아 매개변수와 제한값을 보완했습니다.
- `launch.py`, `run.cmd`, `setup.ps1`: 여러 노트북 셀을 단일 앱으로 실행하고 경로·포트·패키지를
  처리하는 연결 코드입니다. `requirements.txt`는 이 PC에 설치된 검증 버전입니다.
- 일정표 다운로드와 오류·빈 결과 UI는 교육 예제를 실제 발표용 흐름으로 연결하는 코드입니다.

노트북에는 독립된 실습·중간 단계·중복 예제가 섞여 있어 파일 전체를 그대로 복사하지 않았습니다.
핵심 로직을 옮겨 연결했으며, 원문 유지 비율을 산정하거나 100% 재사용이라고 주장하지 않습니다.
RAG·이미지 검색·외부 관광 API·자동 갱신·로그인·실시간 날씨는 선택한 범위에 필요하지 않아 추가하지 않았습니다.

## 사용자 요청 모델 설정 보완

2026-12-03 요청으로 기본 모델을 `gpt-6-luna`, 폴백을 `gpt-5-nano`로 변경했습니다.
`settings.py`는 교육의 환경 변수 방식에 Windows 영구 환경 변수 읽기를 보완합니다.
일정·대화의 기존 교육 흐름은 유지하며 모델별 실행을 감싼 폴백 루프와 실제 사용 모델 표시를 추가했습니다.
폴백 설정도 캐시 키에 포함하고, 두 모델 실패 결과는 캐시하지 않습니다.
