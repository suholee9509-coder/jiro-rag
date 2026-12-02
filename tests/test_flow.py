"""AWS 없이 적재와 질문 답변 흐름을 확인한다.  실행: python3 -m unittest discover tests"""

import csv
import io
import json
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(__file__))

os.environ.update({
    "DOCS_BUCKET": "docs", "VECTOR_INDEX_ARN": "arn:index",
    "GENERATION_MODEL_ID": "global.anthropic.claude-haiku-5-5",
    "EMBEDDING_MODEL_ID": "amazon.titan-embed-text-v2:0", "EMBEDDING_DIMENSION": "64",
})

import common  # noqa: E402
import fakes  # noqa: E402
from ingest import app as ingest  # noqa: E402
from query import app as query  # noqa: E402

DATA = os.path.join(ROOT, "data")
N = 300


def load_rows(n=N):
    with open(os.path.join(DATA, "responses.csv"), encoding="utf-8") as f:
        return list(csv.DictReader(f))[:n]


def csv_bytes(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


class FlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s3, cls.vectors, cls.bedrock, cls.lam = fakes.FakeS3(), fakes.FakeVectors(), fakes.FakeBedrock(), fakes.FakeLambda()
        common._clients.update({"s3": cls.s3, "s3vectors": cls.vectors, "bedrock-runtime": cls.bedrock, "lambda": cls.lam})
        cls.rows = load_rows()
        with open(os.path.join(DATA, "questions.json"), "rb") as f:
            cls.s3.put_object(Bucket="docs", Key="raw/shop/questions.json", Body=f.read())
        cls.s3.put_object(Bucket="docs", Key="raw/shop/responses.csv", Body=csv_bytes(cls.rows))
        cls.event = {"Records": [{"s3": {"bucket": {"name": "docs"}, "object": {"key": "raw/shop/responses.csv"}}}]}
        cls.first = ingest.handler(cls.event, fakes.FakeContext())

    def setUp(self):
        query._cache.clear()
        query._cache["loaded_at"] = 0

    def ask(self, question, history=None):
        event = {"path": "/api/ask", "httpMethod": "POST",
                 "body": json.dumps({"question": question, "history": history or []})}
        response = query.handler(event, None)
        return response["statusCode"], json.loads(response["body"])

    # ---- 적재
    def test_ingest_stores_table_and_vectors(self):
        self.assertEqual(self.first["respondents"], N)
        self.assertEqual(self.first["remaining"], 0)
        table = json.loads(self.s3.objects[("docs", "processed/respondents.json")])
        self.assertEqual(len(table), N)
        self.assertNotIn("q17", table[0])            # 주관식 원문은 표 파일에 넣지 않는다
        self.assertEqual(sum(sum(r["chunks"].values()) for r in table), len(self.vectors.vectors))
        sample = next(iter(self.vectors.vectors.values()))["metadata"]
        for key in ("respondent_id", "question_id", "age_group", "job", "q12", "chunk_text", "answer_text"):
            self.assertIn(key, sample)

    def test_empty_answers_are_skipped(self):
        texts = {v["metadata"]["answer_text"] for v in self.vectors.vectors.values()}
        self.assertFalse(texts & {"없음", "없어요", ".", "x", "ㅇㅇ", "글쎄요"})

    def test_two_topics_become_two_chunks(self):
        multi = [k for k in self.vectors.vectors if k.endswith("#1")]
        self.assertTrue(multi)

    def test_reingest_skips_done_and_adds_new(self):
        before = self.bedrock.calls["split"]
        again = ingest.handler(self.event, fakes.FakeContext())
        self.assertEqual(self.bedrock.calls["split"], before)       # 이미 넣은 응답자는 건너뛴다
        self.assertEqual(again["respondents"], N)
        more = load_rows(N + 30)
        self.s3.put_object(Bucket="docs", Key="raw/shop/responses.csv", Body=csv_bytes(more))
        added = ingest.handler(self.event, fakes.FakeContext())
        self.assertEqual(added["respondents"], N + 30)
        self.assertEqual(self.bedrock.calls["split"], before + 2)   # 새 응답자 30명 = 묶음 2개
        self.s3.put_object(Bucket="docs", Key="raw/shop/responses.csv", Body=csv_bytes(self.rows))

    def test_ingest_continues_itself_when_time_runs_out(self):
        s3, vectors = fakes.FakeS3(), fakes.FakeVectors()
        saved = dict(common._clients)
        common._clients.update({"s3": s3, "s3vectors": vectors})
        try:
            with open(os.path.join(DATA, "questions.json"), "rb") as f:
                s3.put_object(Bucket="docs", Key="raw/shop/questions.json", Body=f.read())
            s3.put_object(Bucket="docs", Key="raw/shop/responses.csv", Body=csv_bytes(self.rows))

            class Ctx(fakes.FakeContext):
                calls = 0

                def get_remaining_time_in_millis(self):
                    Ctx.calls += 1
                    return 900000 if Ctx.calls == 1 else 1000

            self.lam.invocations.clear()
            result = ingest.handler(self.event, Ctx())
            self.assertGreater(result["remaining"], 0)
            self.assertEqual(self.lam.invocations[-1]["round"], 2)
        finally:
            common._clients.clear()
            common._clients.update(saved)

    # ---- 질문 답변
    def expected(self, words, conditions):
        """가짜 판정 규칙으로 직접 센 정답 (조건에 맞는 응답자 중 해당 조각이 있는 사람 수)."""
        people = set()
        for v in self.vectors.vectors.values():
            m = v["metadata"]
            if all(m.get(k) in vals for k, vals in conditions.items()):
                if any(w in m["chunk_text"] for w in words) and "빠" not in m["chunk_text"]:
                    people.add(m["respondent_id"])
        return len(people)

    def test_ask_with_conditions_counts_in_code(self):
        status, body = self.ask("30대 직장인 중에 환불이 불편하다고 한 사람이 몇 명이고 뭐라고 했어?")
        self.assertEqual(status, 200)
        conditions = {"age_group": ["30대"], "job": ["직장인"]}
        self.assertEqual(body["interpretation"]["conditions"], conditions)
        total = sum(1 for r in self.rows if r["age_group"] == "30대" and r["job"] == "직장인")
        self.assertEqual(body["total"], total)
        self.assertEqual(body["count"], self.expected(fakes.REFUND_WORDS, conditions))
        self.assertTrue(body["found"])
        self.assertIn(f'{total}명 중 {body["count"]}명', body["answer"])
        for source in body["sources"]:
            self.assertEqual(source["profile"][0], "30대")
            self.assertEqual(source["profile"][2], "직장인")
            self.assertIn(source["chunk_text"][:4], source["answer_text"])
        self.assertTrue(body["scope"]["all_checked"] or body["scope"]["stop_reason"] == "뒤쪽 묶음에서 더 나오지 않음")

    def test_follow_up_inherits_previous_question(self):
        _, first = self.ask("30대 직장인 중에 환불이 불편하다고 한 사람은?")
        history = [{"question": first["question"], "interpretation": first["interpretation"]}]
        _, second = self.ask("그중 여성은?", history)
        self.assertEqual(second["interpretation"]["conditions"],
                         {"age_group": ["30대"], "job": ["직장인"], "gender": ["여성"]})
        self.assertEqual(second["interpretation"]["topic"], first["interpretation"]["topic"])
        self.assertLessEqual(second["count"], first["count"])
        self.assertLess(second["total"], first["total"])

    def test_no_evidence_skips_answer_model(self):
        before = self.bedrock.calls["answer"]
        _, body = self.ask("경쟁사 가격은 얼마야?")
        self.assertFalse(body["found"])
        self.assertEqual(body["count"], 0)
        self.assertIn("찾지 못했습니다", body["answer"])
        self.assertEqual(self.bedrock.calls["answer"], before)       # 답변 생성 모델을 부르지 않는다
        self.assertGreater(body["scope"]["checked"], 0)

    def test_empty_topic_is_asked_once_more(self):
        real, state = common.chat, {"n": 0}

        def flaky(prompt, system=None, max_tokens=1024):
            if system and "세 가지로 나눕니다" in system:
                state["n"] += 1
                if state["n"] == 1:      # 첫 번째 해석은 찾을 내용을 비워서 돌려준다
                    return '{"conditions": {}, "topic": "", "question_ids": []}', {"in": 1, "out": 1}
            return real(prompt, system, max_tokens)

        common.chat = flaky
        try:
            _, body = self.ask("배송이 느리다고 한 사람이 얼마나 돼?")
        finally:
            common.chat = real
        self.assertEqual(state["n"], 2)
        self.assertEqual(body["kind"], "answer")

    def test_guessed_satisfaction_condition_is_dropped(self):
        real = common.chat

        def guessing(prompt, system=None, max_tokens=1024):
            if system and "세 가지로 나눕니다" in system:
                return ('{"conditions": {"q2": ["불만족"], "age_group": ["30대"]}, "topic": "배송이 느리다", "question_ids": []}',
                        {"in": 1, "out": 1})
            return real(prompt, system, max_tokens)

        common.chat = guessing
        try:
            _, guessed = self.ask("30대 중에 배송이 느리다고 한 사람은?")
            _, stated = self.ask("30대 중에 배송 만족도에 불만족이라고 답했고 배송이 느리다고 한 사람은?")
        finally:
            common.chat = real
        self.assertEqual(guessed["interpretation"]["conditions"], {"age_group": ["30대"]})
        self.assertIn("q2", stated["interpretation"]["conditions"])

    def test_topic_moved_into_condition_uses_question(self):
        real = common.chat

        def moved(prompt, system=None, max_tokens=1024):
            if system and "세 가지로 나눕니다" in system:
                return '{"conditions": {"q2": ["불만족"]}, "topic": "", "question_ids": []}', {"in": 1, "out": 1}
            return real(prompt, system, max_tokens)

        common.chat = moved
        try:
            _, body = self.ask("배송이 느리다고 한 사람은?")
        finally:
            common.chat = real
        self.assertEqual(body["interpretation"]["conditions"], {})
        self.assertNotEqual(body["kind"], "guide")

    def test_greeting_gets_guide(self):
        _, body = self.ask("안녕하세요")
        self.assertEqual(body["kind"], "guide")

    def test_invalid_condition_from_model_is_dropped(self):
        _, body = self.ask("화성인 중에 배송이 느리다고 한 사람은?")
        self.assertNotIn("job", body["interpretation"]["conditions"])

    def test_stops_when_later_batches_have_no_hits(self):
        """해당 조각이 앞쪽 120개에만 있으면, 뒤쪽 묶음에서 더 나오지 않는 곳에서 멈춘다."""
        def item(i, text):
            return {"key": f"k{i}", "metadata": {"question_id": "q17", "chunk_text": text, "respondent_id": f"R{i}"}}

        class Fixed:
            exhausted, pages = False, 0
            items = [item(i, "환불이 너무 오래 걸려요" if i < 120 else "상품 종류가 다양해요") for i in range(2000)]

            def take(self, start, count):
                return self.items[start:start + count]

        confirmed, checked, reason, _, waves = query.confirm_candidates(
            "환불 과정이 불편했다", Fixed(), {"q17": "불편했던 점"}, common.Timer())
        self.assertEqual(len(confirmed), 120)
        self.assertEqual(checked, 400)                 # 2,000개 중 400개만 확인하고 멈춘다
        self.assertEqual(waves, 2)
        self.assertEqual(reason, "뒤쪽 묶음에서 더 나오지 않음")

    def test_checks_everything_when_scope_is_small(self):
        _, body = self.ask("30대 직장인 중에 환불이 불편하다고 한 사람은?")
        self.assertEqual(body["scope"]["checked"], body["scope"]["chunks"])
        self.assertTrue(body["scope"]["all_checked"])

    def test_stops_at_time_budget(self):
        timer = common.Timer()
        timer.started -= 30                            # 이미 30초가 지난 것으로 둔다
        confirmed, checked, reason, _, _ = query.confirm_candidates("환불", None, {}, timer)
        self.assertEqual((confirmed, checked, reason), ([], 0, "시간 한도"))

    def test_wrong_number_in_answer_is_regenerated(self):
        self.bedrock.wrong_numbers = 1
        _, body = self.ask("30대 직장인 중에 환불이 불편하다고 한 사람은?")
        self.assertIn(f'{body["total"]}명 중 {body["count"]}명', body["answer"])

    def test_wrong_number_twice_uses_code_sentence(self):
        self.bedrock.wrong_numbers = 2
        _, body = self.ask("30대 직장인 중에 환불이 불편하다고 한 사람은?")
        self.assertIn(f'{body["total"]}명 중 {body["count"]}명', body["answer"])
        self.assertIn("확인했습니다", body["answer"])

    def test_numbers_ok(self):
        self.assertTrue(query.numbers_ok("30대 직장인 응답자 212명 중 31명이 답했습니다 [1].", 212, 31, 3))
        self.assertFalse(query.numbers_ok("212명 중 30명이 답했습니다.", 212, 31, 3))
        self.assertFalse(query.numbers_ok("212명 중 31명(15%)이 답했습니다.", 212, 31, 3))
        self.assertFalse(query.numbers_ok("212명 중 31명이 답했습니다 [7].", 212, 31, 3))
        self.assertTrue(query.numbers_ok("전체 응답자 1,000명 중 133명이 답했습니다.", 1000, 133, 5))

    def test_thinking_field_fallback(self):
        self.bedrock.reject_thinking = True
        common._state["thinking_field"] = True
        text, _ = common.chat("'연결 확인'이라고만 답해 주세요.")
        self.assertFalse(common._state["thinking_field"])
        self.bedrock.reject_thinking = False
        common._state["thinking_field"] = True

    def test_survey_and_health(self):
        response = query.handler({"path": "/api/survey", "httpMethod": "GET"}, None)
        info = json.loads(response["body"])
        self.assertTrue(info["ready"])
        self.assertEqual(len(info["subjective"]), 5)
        response = query.handler({"path": "/api/health", "httpMethod": "GET"}, None)
        self.assertEqual(len(json.loads(response["body"])["checks"]), 6)
        self.assertEqual(query.handler({"path": "/api/none", "httpMethod": "GET"}, None)["statusCode"], 404)

    def test_empty_question(self):
        status, _ = self.ask("   ")
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
