"""질문 처리 Lambda.

  GET  /api/health   연결 확인 (2주차)
  GET  /api/survey   설문 정보 (문항, 응답자 수)
  POST /api/ask      질문에 답하기

질문 답변 흐름
  ②-1 질문 해석    생성 모델이 질문을 대상(누구), 내용(무엇), 원하는 결과로 나눈다
  ②-2 질문 임베딩  내용 부분을 벡터로 바꾼다
  ②-3 후보 찾기    대상을 검색 조건으로 걸어, 뜻이 가까운 순서로 응답 조각을 받는다
  ②-4 후보 확인    50개씩 묶어 여러 묶음을 동시에 생성 모델에 보내 해당하는 조각을 가려낸다
  ③   답변 생성    인원수는 코드가 세고, 생성 모델은 그 숫자와 원문으로 문장만 쓴다
"""

import json
import os
import platform
import re
import time
from concurrent.futures import ThreadPoolExecutor

import boto3

import common
from common import client, log

DOCS_BUCKET = os.environ.get("DOCS_BUCKET", "")
BATCH_SIZE = 50        # 한 묶음에 넣는 조각 수
WAVE_BATCHES = int(os.environ.get("WAVE_BATCHES", "4"))   # 한 번에 동시에 보내는 묶음 수
PAGE_SIZE = 100        # 벡터 저장소가 한 번에 돌려주는 조각 수
MAX_TOP_K = 10000      # 검색 한 번에 받을 수 있는 최대 조각 수
TIME_BUDGET = 23.0     # API Gateway 제한(29초) 안에 끝내기 위한 처리 시간 한도(초)
WAVE_RESERVE = 9.0     # 다음 확인을 시작하려면 남아 있어야 하는 시간(초)
MAX_QUOTES = 5         # 답변에 넣는 대표 원문 수
MAX_MATCHES = 300      # 화면에 돌려주는 해당 응답 수

_cache = {"loaded_at": 0}


# ---------------------------------------------------------------- 설문 정보
def load_survey():
    """문항 정의와 응답자 표 파일을 읽는다. 1분 동안은 읽어 둔 것을 다시 쓴다."""
    if time.time() - _cache["loaded_at"] < 60 and "survey" in _cache:
        return _cache
    s3 = client("s3")

    def read(key):
        try:
            return json.loads(s3.get_object(Bucket=DOCS_BUCKET, Key=key)["Body"].read())
        except s3.exceptions.NoSuchKey:
            return None

    survey = read("processed/survey.json")
    table = read("processed/respondents.json")
    state = read("processed/ingest_state.json") or {}
    _cache.update({"survey": survey, "table": table or [], "state": state, "loaded_at": time.time()})
    return _cache


def field_labels(survey):
    """조건으로 쓸 수 있는 항목: 프로필 범주와 객관식 문항."""
    fields = {p["id"]: {"label": p["text"], "options": p["options"]} for p in survey["profile"]}
    for q in survey["questions"]:
        if q["type"] == "objective":
            fields[q["id"]] = {"label": q.get("short") or f'문항 {q["no"]}', "options": q["options"], "text": q["text"]}
    return fields


# ---------------------------------------------------------------- ②-1 질문 해석
INTERPRET_SYSTEM = """당신은 설문 응답 검색을 돕는 도우미입니다.
연구자의 질문을 읽고 아래 세 가지로 나눕니다.

1. conditions (대상): 질문이 응답자를 한정하면 그 조건. 질문에 분명히 나온 것만 넣습니다.
   - 반드시 아래 "조건으로 쓸 수 있는 항목"의 id와 보기 값만 씁니다.
   - 값은 목록으로 씁니다. 예: {"age_group": ["30대"], "job": ["직장인"]}
   - "2030"처럼 여러 값이면 목록에 모두 넣습니다. 한정하지 않으면 빈 객체 {}.
   - 객관식 문항(q1~q15)은 질문이 "그 문항에 어떻게 답했는지"를 직접 말할 때만 조건으로 씁니다.
     예: "배송 만족도에 불만족이라고 답한 사람 중에", "멤버십 가입자 중에".
   - 찾을 내용에서 조건을 짐작해 넣지 않습니다. "배송이 느리다고 한 사람"은 주관식에 그렇게 쓴 사람을 찾는 질문이므로
     배송 만족도 조건을 넣지 않고 topic에만 씁니다.
2. topic (내용): 주관식 응답에서 찾을 내용을 한 문장으로. 예: "환불 과정이 불편했다"
   - "몇 명이야?", "얼마나 돼?"처럼 인원수를 묻는 질문도 찾을 내용이 있는 질문입니다. 세려는 내용을 topic에 씁니다.
   - 인사나 잡담처럼 설문 응답에서 찾을 것이 전혀 없을 때만 빈 문자열로 둡니다.
3. question_ids (문항): 질문이 특정 주관식 문항만 가리키면 그 문항 id 목록. 아니면 빈 목록.
   - "불편했던 점 문항에서", "개선 의견 중에"처럼 문항 이름이나 내용을 짚으면 아래 "주관식 문항"에서 맞는 id를 넣습니다.

이어서 묻는 질문 처리
- "그중 여성은?"처럼 앞 질문에 이어 묻으면, 앞 질문의 conditions와 topic을 이어받고 새 조건을 더합니다.
- "그럼 배송은?"처럼 내용만 바꾸면 conditions는 이어받고 topic만 바꿉니다.
- 앞 질문과 상관없는 새 질문이면 이어받지 않습니다.

예시
- 질문: 배송이 느리다고 한 사람이 얼마나 돼?
  출력: {"conditions": {}, "topic": "배송이 느리다", "question_ids": []}
- 질문: 30대 직장인 중에 환불이 불편했다는 사람은?
  출력: {"conditions": {"age_group": ["30대"], "job": ["직장인"]}, "topic": "환불 과정이 불편했다", "question_ids": []}
- 질문: 불편했던 점 문항에서 앱이 느리다고 한 사람은?  (불편했던 점 문항의 id가 q17일 때)
  출력: {"conditions": {}, "topic": "앱이 느리다", "question_ids": ["q17"]}
- 질문: 배송 만족도에 불만족이라고 답한 사람들은 뭐가 불편했대?
  출력: {"conditions": {"q2": ["매우 불만족", "불만족"]}, "topic": "불편했던 점", "question_ids": []}
- 질문: 안녕하세요
  출력: {"conditions": {}, "topic": "", "question_ids": []}

위 예시와 같은 형식의 JSON 한 개만 출력합니다. 설명은 쓰지 않습니다."""


def interpret(question, history, survey):
    fields = field_labels(survey)
    lines = ["[조건으로 쓸 수 있는 항목]"]
    for fid, info in fields.items():
        desc = f' ({info["text"]})' if "text" in info else ""
        lines.append(f'- {fid}: {info["label"]}{desc} = {" / ".join(info["options"])}')
    lines.append("\n[주관식 문항]")
    for q in survey["questions"]:
        if q["type"] == "subjective":
            lines.append(f'- {q["id"]}: {q["short"]} ({q["text"]})')
    if history:
        lines.append("\n[앞의 대화]")
        for turn in history[-4:]:
            lines.append(f'질문: {turn.get("question", "")}')
            lines.append("해석: " + json.dumps(turn.get("interpretation", {}), ensure_ascii=False))
    lines.append(f"\n[이번 질문]\n{question}")
    prompt = "\n".join(lines)
    text, usage = common.chat(prompt, system=INTERPRET_SYSTEM, max_tokens=400)
    parsed = common.parse_json(text)
    if not (parsed.get("topic") or "").strip():
        # 찾을 내용을 비워서 돌려주면 한 번 더 묻는다. 두 번 모두 비어 있을 때만 안내 문구로 간다.
        log("interpret_empty", question=question, reply=text[:300])
        text, again = common.chat(prompt + "\n\n이 질문이 설문 응답에서 찾으려는 내용을 topic에 한 문장으로 써 주세요. "
                                  "찾을 것이 전혀 없는 인사·잡담일 때만 비워 둡니다.",
                                  system=INTERPRET_SYSTEM, max_tokens=400)
        usage = {"in": usage["in"] + again["in"], "out": usage["out"] + again["out"]}
        first, parsed = parsed, common.parse_json(text)
        if not (parsed.get("topic") or "").strip() and (first.get("conditions") or parsed.get("conditions")):
            # 모델이 질문 내용을 전부 조건으로만 옮기고 찾을 내용을 비운 경우: 질문 문장을 그대로 찾을 내용으로 쓴다.
            parsed["topic"] = question

    # 모델이 돌려준 조건은 설문에 실제로 있는 항목과 보기만 남긴다.
    inherited = set()
    for turn in (history or [])[-4:]:
        inherited.update(((turn.get("interpretation") or {}).get("conditions") or {}).keys())
    conditions = {}
    for fid, values in (parsed.get("conditions") or {}).items():
        if fid not in fields:
            continue
        values = values if isinstance(values, list) else [values]
        valid = [v for v in values if v in fields[fid]["options"]]
        # 만족도 문항은 질문이 만족·불만족을 직접 말했거나 앞 질문에서 이어받은 경우에만 조건으로 쓴다.
        # (모델이 "배송이 느리다"를 보고 배송 만족도 조건을 짐작해 넣는 것을 막는다.)
        if "불만족" in fields[fid]["options"] and "만족" not in question and fid not in inherited:
            log("condition_dropped", question=question, field=fid, values=valid)
            continue
        if valid:
            conditions[fid] = valid
    subjective = [q["id"] for q in survey["questions"] if q["type"] == "subjective"]
    question_ids = [q for q in (parsed.get("question_ids") or []) if q in subjective]
    topic = (parsed.get("topic") or "").strip()
    return {"conditions": conditions, "topic": topic, "question_ids": question_ids}, usage


# ---------------------------------------------------------------- ②-3 후보 찾기
def build_filter(conditions, question_ids):
    parts = [{fid: {"$in": values}} for fid, values in conditions.items()]
    if question_ids:
        parts.append({"question_id": {"$in": question_ids}})
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {"$and": parts}


class Candidates:
    """조건에 맞는 조각을 질문과 뜻이 가까운 순서로, 필요한 만큼만 받아 온다."""

    def __init__(self, vector, metadata_filter, total):
        self.vector, self.filter = vector, metadata_filter
        self.top_k = max(1, min(total, MAX_TOP_K))
        self.items, self.token, self.exhausted, self.pages = [], None, False, 0

    def fetch_page(self):
        kwargs = {
            "indexArn": common.VECTOR_INDEX_ARN,
            "queryVector": {"float32": self.vector},
            "topK": self.top_k,
            "returnMetadata": True,
            "returnDistance": True,
        }
        if self.filter:
            kwargs["filter"] = self.filter
        if self.token:
            kwargs["nextToken"] = self.token
        result = client("s3vectors").query_vectors(**kwargs)
        self.pages += 1
        self.items.extend(result.get("vectors", []))
        self.token = result.get("nextToken")
        if not self.token or not result.get("vectors"):
            self.exhausted = True

    def take(self, start, count):
        while len(self.items) < start + count and not self.exhausted:
            self.fetch_page()
        return self.items[start:start + count]


# ---------------------------------------------------------------- ②-4 후보 확인
CONFIRM_SYSTEM = """당신은 설문 응답을 가려내는 도우미입니다.
"찾는 내용"과 번호가 붙은 응답 조각 목록을 받습니다.
각 조각이 찾는 내용에 해당하는 경험이나 의견을 말하고 있는지 판정합니다.

규칙
- 표현이 달라도 뜻이 같으면 해당합니다. 예: 찾는 내용이 "환불이 불편했다"일 때 "돈 돌려받기까지 한참 걸렸어요"는 해당.
- 뜻이 반대이면 해당하지 않습니다. 예: 찾는 내용이 "배송이 느리다"일 때 "배송이 빨라요"는 해당하지 않음.
- 주제만 같고 찾는 내용을 말하지 않으면 해당하지 않습니다.
- 대상을 짚지 않은 두루뭉술한 말은 해당하지 않습니다. 예: 찾는 내용이 "상품 품질이 좋다"일 때
  "잘 쓰고 있어요", "지금도 충분히 좋아요", "전반적으로 만족합니다"는 품질을 직접 말하지 않았으므로 해당하지 않음.
- 확실하지 않으면 해당하지 않는 것으로 합니다.

해당하는 조각의 번호만 아래 형식의 JSON으로 출력합니다. 설명은 쓰지 않습니다.
{"match": [번호, 번호]}"""


def confirm_batch(topic, batch, shorts):
    lines = [f"찾는 내용: {topic}", "", "응답 조각"]
    for n, item in enumerate(batch, 1):
        meta = item["metadata"]
        lines.append(f'{n}. [{shorts.get(meta["question_id"], "")}] {meta["chunk_text"]}')
    text, usage = common.chat("\n".join(lines), system=CONFIRM_SYSTEM, max_tokens=600)
    numbers = common.parse_json(text).get("match", [])
    hits = [batch[n - 1] for n in numbers if isinstance(n, int) and 1 <= n <= len(batch)]
    return hits, usage


def confirm_candidates(topic, candidates, shorts, timer):
    """가까운 쪽부터 묶음 단위로 동시에 확인하고, 뒤쪽 묶음에서 더 나오지 않으면 멈춘다."""
    confirmed, checked, tokens, waves = [], 0, {"in": 0, "out": 0}, 0
    stop_reason = "끝까지 확인"
    with ThreadPoolExecutor(max_workers=WAVE_BATCHES) as pool:
        while True:
            if timer.elapsed() > TIME_BUDGET - WAVE_RESERVE:
                stop_reason = "시간 한도"
                break
            items = candidates.take(checked, BATCH_SIZE * WAVE_BATCHES)
            if not items:
                break
            batches = [items[i:i + BATCH_SIZE] for i in range(0, len(items), BATCH_SIZE)]
            results = list(pool.map(lambda b: confirm_batch(topic, b, shorts), batches))
            waves += 1
            checked += len(items)
            for hits, usage in results:
                confirmed.extend(hits)
                tokens["in"] += usage["in"]
                tokens["out"] += usage["out"]
            if len(items) < BATCH_SIZE * WAVE_BATCHES and candidates.exhausted:
                break
            # 이번에 동시에 확인한 묶음 전체에서 하나도 나오지 않았을 때만 멈춘다.
            if sum(len(hits) for hits, _ in results) == 0:
                stop_reason = "뒤쪽 묶음에서 더 나오지 않음"
                break
    return confirmed, checked, stop_reason, tokens, waves


# ---------------------------------------------------------------- ③ 인원수 계산과 답변
def matches_conditions(row, conditions):
    return all(row.get(fid) in values for fid, values in conditions.items())


def describe_conditions(conditions, fields):
    """적용된 조건을 사람이 읽는 말로 바꾼다. 예: 30대 직장인 · 멤버십 가입 응답자"""
    if not conditions:
        return "전체 응답자"
    people, others = [], []
    for fid, values in conditions.items():
        value = "·".join(values)
        if fid in ("age_group", "gender", "job"):
            people.append(value)
        else:
            others.append(f'{fields[fid]["label"]} {value}')
    return " · ".join(filter(None, [" ".join(people)] + others)) + " 응답자"


ANSWER_SYSTEM = """당신은 설문 결과를 연구자에게 전하는 도우미입니다.
넘겨받은 숫자와 응답 원문만으로 답을 씁니다.

규칙
- 첫 문장에 "전체 인원 중 해당 인원"을 넘겨받은 숫자 그대로 씁니다. 예: "30대 직장인 응답자 212명 중 31명이 …"
- 넘겨받은 두 숫자 말고 다른 인원수나 비율(%)은 쓰지 않습니다.
- 이어서 응답 원문에 나온 내용을 한두 문장으로 정리하고, 근거가 된 원문 번호를 문장 끝에 [1], [2]처럼 붙입니다.
- 원문에 없는 내용, 추측, 조언은 쓰지 않습니다.
- 전체 2~3문장, 존댓말(~습니다)로 씁니다. 머리말이나 맺음말은 쓰지 않습니다."""


def write_answer(question, topic, target, total, count, quotes):
    lines = [f"질문: {question}", f"찾은 내용: {topic}", f"대상: {target}",
             f"전체 인원: {total}명", f"해당 인원: {count}명", "", "응답 원문"]
    for n, quote in enumerate(quotes, 1):
        lines.append(f'[{n}] "{quote["chunk_text"]}"')
    prompt = "\n".join(lines)
    usage_total = {"in": 0, "out": 0}
    for attempt in (1, 2):
        text, usage = common.chat(prompt, system=ANSWER_SYSTEM, max_tokens=500)
        usage_total["in"] += usage["in"]
        usage_total["out"] += usage["out"]
        if numbers_ok(text, total, count, len(quotes)):
            return text, usage_total, attempt, False
    # 두 번 모두 숫자가 맞지 않으면 코드가 만든 문장을 쓴다.
    fallback = f"{target} {total}명 중 {count}명의 응답에서 '{topic}'에 해당하는 내용을 확인했습니다. 대표 원문은 아래 출처에서 볼 수 있습니다."
    return fallback, usage_total, 2, True


def numbers_ok(text, total, count, quote_count):
    """답변 문장의 인원수가 코드가 계산한 값과 같은지, 출처 번호가 실제로 있는지 대조한다."""
    people = [int(n.replace(",", "")) for n in re.findall(r"(\d[\d,]*)\s*명", text)]
    if count not in people or any(n not in (total, count) for n in people):
        return False
    if "%" in text or "퍼센트" in text:
        return False
    cites = [int(n) for n in re.findall(r"\[(\d+)\]", text)]
    return all(1 <= n <= quote_count for n in cites)


def source_view(item, questions, n=None):
    meta = item["metadata"]
    question = questions[meta["question_id"]]
    view = {
        "key": item["key"],
        "chunk_text": meta["chunk_text"],
        "answer_text": meta["answer_text"],
        "question_no": question["no"],
        "question_short": question["short"],
        "question_text": question["text"],
        "respondent_id": meta["respondent_id"],
        "profile": [meta.get("age_group"), meta.get("gender"), meta.get("job"), meta.get("usage_period")],
    }
    if n is not None:
        view["n"] = n
    return view


def ask(body):
    timer = common.Timer()
    question = (body.get("question") or "").strip()[:500]
    history = body.get("history") or []
    if not question:
        return 400, {"message": "질문을 입력해 주세요."}
    data = load_survey()
    survey, table = data["survey"], data["table"]
    if not survey or not table:
        return 503, {"message": "아직 설문 데이터가 적재되지 않았습니다. 적재가 끝난 뒤 다시 시도해 주세요."}
    fields = field_labels(survey)
    questions = {q["id"]: q for q in survey["questions"]}
    subjective = [qid for qid, q in questions.items() if q["type"] == "subjective"]
    shorts = {qid: questions[qid]["short"] for qid in subjective}
    tokens = {"in": 0, "out": 0}

    def add(usage):
        tokens["in"] += usage["in"]
        tokens["out"] += usage["out"]

    # ②-1 질문 해석
    interpretation, usage = interpret(question, history, survey)
    add(usage)
    timer.mark("interpret")
    conditions, topic, question_ids = interpretation["conditions"], interpretation["topic"], interpretation["question_ids"]
    target = describe_conditions(conditions, fields)
    scope_rows = [row for row in table if matches_conditions(row, conditions)]
    scope_questions = question_ids or subjective
    scope_chunks = sum(row.get("chunks", {}).get(qid, 0) for row in scope_rows for qid in scope_questions)
    scope = {
        "target": target,
        "conditions": [{"id": fid, "label": fields[fid]["label"], "values": values} for fid, values in conditions.items()],
        "questions": [{"no": questions[q]["no"], "short": questions[q]["short"]} for q in scope_questions],
        "respondents": len(scope_rows),
        "chunks": scope_chunks,
    }
    result = {"question": question, "interpretation": interpretation, "scope": scope}

    if not topic:
        result.update({"found": False, "answer": "설문 응답에서 찾을 내용을 알려 주세요. 예: \"배송이 느리다고 한 사람이 얼마나 돼?\"",
                       "kind": "guide"})
        log("ask", kind="guide", question=question, conditions=conditions, topic="", answered=False,
            reason="찾을 내용 없음", tokens=tokens, tokens_in=tokens["in"], tokens_out=tokens["out"], ms=timer.steps, total_ms=round(timer.elapsed() * 1000))
        return 200, result

    confirmed, checked, stop_reason, waves, pages = [], 0, "조건에 맞는 응답 조각 없음", 0, 0
    if scope_chunks:
        # ②-2 질문 임베딩
        vector = common.embed(topic)
        timer.mark("embed")
        # ②-3 후보 찾기 + ②-4 후보 확인
        candidates = Candidates(vector, build_filter(conditions, question_ids), scope_chunks)
        confirmed, checked, stop_reason, usage, waves = confirm_candidates(topic, candidates, shorts, timer)
        add(usage)
        pages = candidates.pages
        timer.mark("search_confirm")
    scope.update({"checked": checked, "stop_reason": stop_reason, "all_checked": checked >= scope_chunks})

    # ③ 인원수는 코드가 센다: 확인된 조각의 응답자 번호를 중복 없이.
    respondents = []
    for item in confirmed:
        rid = item["metadata"]["respondent_id"]
        if rid not in respondents:
            respondents.append(rid)
    count, total = len(respondents), len(scope_rows)
    result.update({"count": count, "total": total})

    if count == 0:
        # 근거가 없으면 답변 생성 모델을 부르지 않는다.
        result.update({"found": False, "kind": "none",
                       "answer": "해당하는 응답을 찾지 못했습니다."})
        log("ask", kind="none", question=question, conditions=conditions, topic=topic, question_ids=question_ids,
            scope_chunks=scope_chunks, checked=checked, confirmed=0, respondents=0, answered=False,
            stop_reason=stop_reason, waves=waves, pages=pages, tokens=tokens, tokens_in=tokens["in"], tokens_out=tokens["out"], ms=timer.steps,
            total_ms=round(timer.elapsed() * 1000))
        return 200, result

    # 대표 원문: 뜻이 가까운 순서로, 응답자가 겹치지 않게.
    quotes, seen = [], set()
    for item in confirmed:
        rid = item["metadata"]["respondent_id"]
        if rid not in seen:
            seen.add(rid)
            quotes.append(item)
        if len(quotes) == MAX_QUOTES:
            break
    answer, usage, attempts, used_fallback = write_answer(
        question, topic, target, total, count, [q["metadata"] for q in quotes])
    add(usage)
    timer.mark("answer")
    result.update({
        "found": True, "kind": "answer", "answer": answer,
        "sources": [source_view(item, questions, n) for n, item in enumerate(quotes, 1)],
        "matches": [source_view(item, questions) for item in confirmed[:MAX_MATCHES]],
        "match_chunks": len(confirmed),
    })
    log("ask", kind="answer", question=question, conditions=conditions, topic=topic, question_ids=question_ids,
        scope_chunks=scope_chunks, checked=checked, confirmed=len(confirmed), respondents=count, total=total,
        answered=True, stop_reason=stop_reason, waves=waves, pages=pages,
        answer_attempts=attempts, answer_fallback=used_fallback,
        source_keys=[item["key"] for item in quotes], tokens=tokens, tokens_in=tokens["in"], tokens_out=tokens["out"],
        ms=timer.steps, total_ms=round(timer.elapsed() * 1000))
    result["timing_ms"] = {**timer.steps, "total": round(timer.elapsed() * 1000)}
    return 200, result


def survey_info():
    data = load_survey()
    survey, table, state = data["survey"], data["table"], data["state"]
    if not survey:
        return 200, {"ready": False}
    return 200, {
        "ready": bool(table),
        "title": survey["title"],
        "note": survey.get("note", ""),
        "respondents": len(table),
        "chunks": (state.get("totals") or {}).get("chunks", 0),
        "ingest_complete": state.get("complete", False),
        "profile": survey["profile"],
        "subjective": [{"no": q["no"], "short": q["short"], "text": q["text"]}
                       for q in survey["questions"] if q["type"] == "subjective"],
        "objective_count": sum(1 for q in survey["questions"] if q["type"] == "objective"),
    }


# ---------------------------------------------------------------- 연결 확인 (2주차)
def run_check(name, label, func):
    started = time.perf_counter()
    try:
        detail, ok = func(), True
    except Exception as error:  # 어떤 단계가 막혔는지 그대로 보여주기 위해 모두 잡는다.
        detail, ok = {"error": type(error).__name__, "message": str(error)[:300]}, False
    return {"name": name, "label": label, "ok": ok,
            "ms": round((time.perf_counter() - started) * 1000), "detail": detail}


def health():
    state = {}

    def docs_bucket():
        result = client("s3").list_objects_v2(Bucket=DOCS_BUCKET, Prefix="processed/", MaxKeys=10)
        return {"bucket": DOCS_BUCKET, "files_in_processed": result.get("KeyCount", 0)}

    def vector_index():
        index = client("s3vectors").get_index(indexArn=common.VECTOR_INDEX_ARN).get("index", {})
        detail = {"index": index.get("indexName"), "dimension": index.get("dimension"), "distance": index.get("distanceMetric")}
        if "indexMode" in index:
            detail["index_mode"] = index["indexMode"]
        return detail

    def embedding():
        state["vector"] = common.embed("배송이 생각보다 느렸어요")
        return {"model": common.EMBEDDING_MODEL_ID, "vector_length": len(state["vector"])}

    def vector_query():
        if "vector" not in state:
            raise RuntimeError("임베딩 확인이 실패해 검색을 시도하지 못했습니다.")
        result = client("s3vectors").query_vectors(
            indexArn=common.VECTOR_INDEX_ARN, queryVector={"float32": state["vector"]},
            topK=3, returnMetadata=True, returnDistance=True)
        return {"results": len(result.get("vectors", []))}

    def generation():
        text, usage = common.chat("'연결 확인'이라고만 답해 주세요.", max_tokens=200)
        if not text:
            raise RuntimeError("모델이 글을 돌려주지 않았습니다.")
        return {"model": common.GENERATION_MODEL_ID, "reply": text, "input_tokens": usage["in"], "output_tokens": usage["out"]}

    checks = [
        run_check("runtime", "실행 환경", lambda: {"python": platform.python_version(), "boto3": boto3.__version__, "region": common.REGION}),
        run_check("docs_bucket", "문서 버킷 접근", docs_bucket),
        run_check("vector_index", "벡터 인덱스 접근", vector_index),
        run_check("embedding", "임베딩 모델 호출", embedding),
        run_check("vector_query", "벡터 검색", vector_query),
        run_check("generation", "생성 모델 호출", generation),
    ]
    log("health", ok=all(c["ok"] for c in checks), steps={c["name"]: {"ok": c["ok"], "ms": c["ms"]} for c in checks})
    return 200, {"ok": all(c["ok"] for c in checks), "checks": checks}


def respond(status, body):
    return {"statusCode": status,
            "headers": {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"},
            "body": json.dumps(body, ensure_ascii=False)}


def route(event):
    path, method = event.get("path", ""), event.get("httpMethod", "")
    try:
        if method == "GET" and path == "/api/health":
            return respond(*health())
        if method == "GET" and path == "/api/survey":
            return respond(*survey_info())
        if method == "POST" and path == "/api/ask":
            try:
                body = json.loads(event.get("body") or "{}")
            except ValueError:
                body = None
            if not isinstance(body, dict):
                return respond(400, {"message": "요청 형식이 올바르지 않습니다."})
            return respond(*ask(body))
    except Exception as error:
        log("error", path=path, error=type(error).__name__, message=str(error)[:500])
        return respond(500, {"message": "처리 중 오류가 발생했습니다.", "error": type(error).__name__, "detail": str(error)[:300]})
    return respond(404, {"message": "없는 경로입니다."})


def handler(event, context):
    # 모든 요청에 대해 경로, 응답 코드, 걸린 시간을 한 줄씩 남긴다 (운영 화면의 요청 수·오류 집계에 쓴다).
    started = time.perf_counter()
    response = route(event)
    log("request", method=event.get("httpMethod", ""), path=event.get("path", ""),
        status=response["statusCode"], ms=round((time.perf_counter() - started) * 1000))
    return response
