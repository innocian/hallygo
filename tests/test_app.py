"""실제 CSV·Streamlit 화면·캐시·모의 AI를 검증. 외부 API 호출/비용 없음."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["OPENAI_API_KEY"] = ""

# AppTest.from_file에는 임시 코드 파일이 필요하지 않다. Windows의
# TemporaryDirectory 정리 권한 문제를 피하고 테스트 전용 작업 경로를 사용.
test_temp = ROOT / "test-results" / "apptest-temp"
test_temp.mkdir(parents=True, exist_ok=True)
with patch("tempfile.TemporaryDirectory", return_value=SimpleNamespace(name=str(test_temp))):
    from streamlit.testing.v1 import AppTest

from ai_service import candidate_json, chat_reply, clear_ai_cache, generate_plan
from data_service import DATA_PATH, load_data, nearby_places, parse_data, search_places
from maps import make_map
from planner import local_plan, plan_frame, validate_plan
from settings import DEFAULT_MODEL, DEFAULT_FALLBACK_MODEL, get_settings, read_windows_environment


class SettingsTests(unittest.TestCase):
    def test_machine_environment_is_used_without_exposing_key(self):
        values = {"OPENAI_API_KEY": ("fake-machine-key", "시스템 환경 변수")}
        with patch.dict(os.environ, {}, clear=True), patch("settings.read_windows_environment", side_effect=lambda name: values.get(name, ("", ""))), patch("settings.dotenv_values", return_value={}):
            settings = get_settings()
        self.assertEqual(settings.api_key, "fake-machine-key")
        self.assertEqual(settings.key_source, "시스템 환경 변수")
        self.assertEqual(settings.model, "gpt-6-luna")
        self.assertEqual(settings.fallback_model, "gpt-5-nano")
        self.assertNotIn("fake-machine-key", repr(settings))

    def test_process_environment_overrides_persisted_settings(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fake-process", "OPENAI_MODEL": "primary-override", "OPENAI_FALLBACK_MODEL": "backup-override"}), patch("settings.dotenv_values", return_value={"OPENAI_API_KEY": "fake-file"}):
            settings = get_settings()
        self.assertEqual(settings.api_key, "fake-process")
        self.assertEqual(settings.model, "primary-override")
        self.assertEqual(settings.fallback_model, "backup-override")

    def test_explicit_empty_process_key_disables_persisted_key(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}), patch("settings.read_windows_environment", return_value=("fake-machine", "시스템 환경 변수")):
            self.assertFalse(get_settings().api_key)


class DataAndPlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df, cls.revision = load_data()

    def test_original_training_data_unchanged(self):
        self.assertEqual(DATA_PATH.read_bytes(), (ROOT.parent / "streamlit" / "전남.csv").read_bytes())
        self.assertEqual(len(self.df), 583)
        self.assertEqual(int(self.df.has_coords.sum()), 580)
        self.assertEqual(int((~self.df.in_scope).sum()), 1)
        self.assertTrue(search_places(self.df).in_scope.all())

    def test_data_cache_hit_and_content_invalidation(self):
        payload = DATA_PATH.read_bytes()
        parse_data.clear()
        with patch("data_service.pd.read_csv", wraps=__import__("pandas").read_csv) as reader:
            a = parse_data(payload, self.revision)
            b = parse_data(payload, self.revision)
            self.assertEqual(reader.call_count, 1)
            self.assertEqual(a.title.tolist(), b.title.tolist())
            changed = payload.replace("가거도".encode(), "새명소".encode())
            c = parse_data(changed, hashlib.sha256(changed).hexdigest())
            self.assertEqual(reader.call_count, 2)
            self.assertNotEqual(a.iloc[0].title, c.iloc[0].title)

    def test_cache_returns_independent_dataframes(self):
        first, _ = load_data()
        first.loc[0, "title"] = "수정"
        second, _ = load_data()
        self.assertNotEqual(second.iloc[0].title, "수정")

    def test_search_literal_and_empty_result(self):
        self.assertTrue(search_places(self.df, keyword="[.*").empty)
        self.assertTrue(search_places(self.df, keyword="없는관광지12345").empty)
        rows = search_places(self.df, "여수시", "자연·풍경")
        self.assertTrue(rows.region.eq("여수시").all())
        self.assertTrue(rows.category.eq("자연·풍경").all())

    def test_nearby_distances_sorted_and_radius_enforced(self):
        origin = self.df[self.df.title.eq("오동도 등대")].iloc[0]
        rows = nearby_places(self.df, origin.contentid, 10, 20)
        self.assertGreater(len(rows), 0)
        self.assertNotIn(origin.contentid, rows.contentid.tolist())
        self.assertTrue(rows.distance_km.is_monotonic_increasing)
        self.assertTrue(rows.distance_km.le(20).all())
        self.assertTrue(rows.has_coords.all())
        self.assertTrue(nearby_places(self.df, "missing").empty)
        invalid = self.df[~self.df.has_coords].iloc[0]
        self.assertTrue(nearby_places(self.df, invalid.contentid).empty)

    def test_seven_day_plan_no_duplicates(self):
        plan = local_plan(self.df, "여수시", "전체", 7, 5)
        ids = [pid for day in plan["days"] for pid in day["place_ids"]]
        self.assertEqual(len(ids), len(set(ids)))
        allowed = set(search_places(self.df, "여수시").query("has_coords").contentid)
        self.assertFalse(validate_plan(plan, allowed, 7, 5))

    def test_sparse_plan_and_map(self):
        from datetime import date
        plan = local_plan(self.df, "여수시", "산업·이색", 7, 5)
        frame = plan_frame(plan, self.df, date(2026, 12, 31))
        self.assertEqual(len(plan["days"]), 7)
        html = make_map(frame, itinerary=True).get_root().render()
        self.assertIn("openstreetmap", html.lower())
        if len(frame):
            self.assertIn(str(frame.iloc[0]["관광지"]), html)

    def test_reject_fabricated_duplicate_or_wrong_day(self):
        allowed = {"a", "b"}
        self.assertTrue(validate_plan({"days": [{"day": 1, "place_ids": ["madeup"]}]}, allowed, 1, 2))
        self.assertTrue(validate_plan({"days": [{"day": 1, "place_ids": ["a", "a"]}]}, allowed, 1, 2))
        self.assertTrue(validate_plan({"days": [{"day": 2, "place_ids": ["a", "b"]}]}, allowed, 1, 2))


class AICacheAndWorkflowTests(unittest.TestCase):
    def setUp(self):
        clear_ai_cache()
        self.df, self.revision = load_data()
        self.request = {"region": "여수시", "category": "전체", "days": 2, "per_day": 3,
                        "start": "2026-12-03", "companion": "가족과 함께", "wishes": ""}
        self.candidates = candidate_json(self.df, self.request)
        self.good_plan = local_plan(self.df, "여수시", "전체", 2, 3)
        self.good_plan.pop("mode")
        self.request_json = json.dumps(self.request, ensure_ascii=False)

    def fake_model(self, invalid_first=False, always_invalid=False):
        state = {"calls": 0}
        good = self.good_plan
        class FakeModel:
            def with_structured_output(self, schema):
                return self
            def invoke(self, prompt):
                state["calls"] += 1
                plan = copy.deepcopy(good)
                if always_invalid or (invalid_first and state["calls"] == 1):
                    plan["days"][0]["place_ids"][0] = "FAKE_ID"
                return SimpleNamespace(model_dump=lambda: plan)
        return FakeModel(), state

    def test_ai_cache_keys_cover_user_model_data_request_and_nonce(self):
        fake, state = self.fake_model()
        args = ["fake-key", "training-model", self.revision, self.request_json, self.candidates, "session-a", 0]
        with patch("ai_service.get_llm", return_value=fake):
            generate_plan(*args)
            generate_plan(*args)
            self.assertEqual(state["calls"], 1)
            for index, value in [(0, "rotated-key"), (1, "other-model"), (2, "new-data"),
                                 (3, self.request_json.replace("가족과 함께", "친구와 함께")), (5, "session-b"), (6, 1)]:
                variant = args.copy()
                variant[index] = value
                generate_plan(*variant)
            self.assertEqual(state["calls"], 7)
        self.assertEqual(generate_plan._info.ttl, 1800)
        self.assertEqual(generate_plan._info.max_entries, 64)

    def test_graph_retries_invalid_schedule_once(self):
        fake, state = self.fake_model(invalid_first=True)
        with patch("ai_service.get_llm", return_value=fake):
            plan = generate_plan("fake", "model", self.revision, self.request_json, self.candidates, "retry-user", 0)
        self.assertEqual(state["calls"], 2)
        self.assertNotIn("FAKE_ID", str(plan))

    def test_failed_ai_result_not_cached(self):
        fake, state = self.fake_model(always_invalid=True)
        with patch("ai_service.get_llm", return_value=fake):
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    generate_plan("fake", "model", self.revision, self.request_json, self.candidates, "failed-user", 0)
        self.assertEqual(state["calls"], 8)

    def test_schedule_falls_back_and_caches_used_model(self):
        args = ["fake-key", "gpt-6-luna", self.revision, self.request_json, self.candidates, "fallback-user", 0]
        with patch("ai_service._generate_plan_with_model", side_effect=[RuntimeError("primary failed"), {**self.good_plan, "mode": "ai"}]) as execute:
            result = generate_plan(*args, fallback_model="gpt-5-nano")
            again = generate_plan(*args, fallback_model="gpt-5-nano")
        self.assertEqual([call.args[1] for call in execute.call_args_list], ["gpt-6-luna", "gpt-5-nano"])
        self.assertEqual(result, again)
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["model_used"], "gpt-5-nano")

    def test_fallback_configuration_is_part_of_schedule_cache_key(self):
        args = ["fake-key", "primary", self.revision, self.request_json, self.candidates, "fallback-cache-user", 0]
        with patch("ai_service._generate_plan_with_model", return_value={**self.good_plan, "mode": "ai"}) as execute:
            generate_plan(*args, fallback_model="backup-a")
            generate_plan(*args, fallback_model="backup-b")
        self.assertEqual(execute.call_count, 2)

    def test_same_primary_and_backup_not_called_twice(self):
        with patch("ai_service._generate_plan_with_model", side_effect=RuntimeError("failed")) as execute:
            with self.assertRaises(RuntimeError):
                generate_plan("fake", "same-model", self.revision, self.request_json, self.candidates, "duplicate-model", 0, fallback_model="same-model")
        self.assertEqual(execute.call_count, 1)

    def test_chat_fallback_and_both_fail_without_caching(self):
        args = ["fake-key", "gpt-6-luna", self.revision, DATA_PATH.read_bytes(), '[]', self.request_json, "[]", "chat-fallback-user"]
        with patch("ai_service._chat_reply_with_model", side_effect=[RuntimeError("primary failed"), {"text": "폴백 응답", "updated_plan": None}]) as execute:
            reply = chat_reply(*args, fallback_model="gpt-5-nano")
        self.assertEqual([call.args[1] for call in execute.call_args_list], ["gpt-6-luna", "gpt-5-nano"])
        self.assertEqual(reply["model_used"], "gpt-5-nano")
        self.assertTrue(reply["fallback_used"])
        chat_reply.clear()
        with patch("ai_service._chat_reply_with_model", side_effect=RuntimeError("both failed")) as execute:
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    chat_reply(*args, fallback_model="gpt-5-nano")
        self.assertEqual(execute.call_count, 4)

    def test_chat_cache_includes_full_history_and_session(self):
        calls = []
        class FakeAgent:
            def invoke(self, data, config):
                calls.append(data)
                return {"messages": [SimpleNamespace(content="조회 결과입니다.")]}
        history = json.dumps([{"role": "user", "content": "여수 명소"}], ensure_ascii=False)
        args = ["fake", "model", self.revision, DATA_PATH.read_bytes(), history, self.request_json, "[]", "user1"]
        with patch("langchain.agents.create_agent", return_value=FakeAgent()), patch("ai_service.get_llm", return_value=object()):
            chat_reply(*args)
            chat_reply(*args)
            self.assertEqual(len(calls), 1)
            changed = args.copy()
            changed[4] = json.dumps([{"role": "assistant", "content": "이전 응답"}, {"role": "user", "content": "여수 명소"}], ensure_ascii=False)
            chat_reply(*changed)
            changed = args.copy()
            changed[7] = "user2"
            chat_reply(*changed)
        self.assertEqual(len(calls), 3)

    def test_chat_plan_update_uses_only_validated_ids(self):
        good = self.good_plan
        observed = []
        def fake_create_agent(**kwargs):
            tool = next(t for t in kwargs["tools"] if t.name == "update_trip_plan")
            class FakeAgent:
                def invoke(self, data, config):
                    bad = copy.deepcopy(good)
                    bad["days"][0]["place_ids"][0] = "INVENTED"
                    observed.append(tool.invoke({"plan_json": json.dumps(bad)}))
                    observed.append(tool.invoke({"plan_json": json.dumps(good)}))
                    return {"messages": [SimpleNamespace(content="일정을 변경했습니다.")]}
            return FakeAgent()
        with patch("langchain.agents.create_agent", side_effect=fake_create_agent), patch("ai_service.get_llm", return_value=object()):
            result = chat_reply("fake", "model", self.revision, DATA_PATH.read_bytes(),
                                '[{"role":"user","content":"일정 바꿔줘"}]', self.request_json, '[{"관광지":"오동도"}]', "edit-user")
        self.assertIn("실패", observed[0])
        self.assertIn("반영", observed[1])
        self.assertNotIn("INVENTED", str(result["updated_plan"]))


class ScreenTests(unittest.TestCase):
    def app(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        self.assertFalse(at.exception)
        return at

    def test_local_schedule_rerun_and_nearby_navigation(self):
        at = self.app()
        at.button(key="FormSubmitter:trip_form-기본 일정 만들기").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.session_state.plan["days"]), 2)
        before = copy.deepcopy(at.session_state.plan)
        at.run()
        self.assertEqual(at.session_state.plan, before)
        button = next(b for b in at.button if str(b.key).startswith("plan_near_"))
        button.click().run()
        self.assertEqual(at.session_state.view, "주변 관광지")
        self.assertFalse(at.exception)

    def test_search_no_results_and_no_key_chat(self):
        at = self.app()
        at.session_state.view = "관광지 탐색"
        at.run()
        at.text_input[0].set_value("존재하지않는관광지xyz")
        at.button(key="FormSubmitter:search_form-관광지 검색").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any("검색 결과가 없습니다" in x.value for x in at.info))
        at.session_state.view = "가이드와 대화"
        at.run()
        self.assertFalse(at.exception)
        self.assertTrue(at.chat_input[0].disabled)

    def test_cache_clear_removes_itinerary(self):
        at = self.app()
        at.button(key="FormSubmitter:trip_form-기본 일정 만들기").click().run()
        next(b for b in at.button if b.label == "캐시 비우고 데이터 다시 읽기").click().run()
        self.assertFalse(at.exception)
        self.assertIsNone(at.session_state.plan)

    def test_ai_failure_falls_back_to_local_itinerary(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fake-test-key"}):
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
            at.toggle(key="use_ai").set_value(True).run()
            with patch("ai_service.generate_plan", side_effect=RuntimeError("mock failure")):
                at.button(key="FormSubmitter:trip_form-AI 일정 만들기").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state.plan["mode"], "local")
        self.assertTrue(any("기본 일정" in w.value for w in at.warning))


if __name__ == "__main__":
    unittest.main(verbosity=2)
