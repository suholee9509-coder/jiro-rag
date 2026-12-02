"""적재 Lambda. 설문 응답 파일을 읽어 벡터 저장소에 넣는다.

문서 버킷의 원본 폴더(raw/)에 응답 CSV가 올라오면 자동으로 시작한다.

  ⓑ 응답자 표 파일 정리 + 주관식 답을 내용별로 나누기 (생성 모델)
  ⓒ 조각을 "문항 내용 + 조각 글"로 임베딩 (임베딩 모델)
  ⓓ 벡터 + 조각 글 + 원래 답 + 부가 정보를 벡터 인덱스에 저장

이미 넣은 응답자 번호는 건너뛴다. 실행 시간이 모자라면 진행 상태를 저장하고
자기 자신을 다시 불러 이어서 처리한다.
"""

import csv
import io
import json
import os
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import common
from common import client, log

GROUP_SIZE = 15          # 생성 모델 한 번에 보내는 응답자 수
WORKERS = 6              # 동시에 처리하는 묶음 수
SAFETY_SECONDS = 120     # 남은 실행 시간이 이보다 적으면 멈추고 이어서 처리
MAX_ROUNDS = 8           # 이어서 처리하는 최대 횟수
STATE_KEY = "processed/ingest_state.json"
TABLE_KEY = "processed/respondents.json"
SURVEY_KEY = "processed/survey.json"
EMPTY_ANSWERS = {"", ".", "..", "x", "X", "ㅇㅇ", "ㄴㄴ", "-", "없음", "없음.", "없어요", "없습니다",
                 "딱히 없어요", "특별히 없음", "잘 모르겠어요", "모르겠어요", "글쎄요", "생각 안 남"}

SPLIT_SYSTEM = """당신은 설문 주관식 답을 정리하는 도우미입니다.
각 답을 내용별 조각으로 나눕니다.

규칙
- 한 답에 서로 다른 내용이 둘 이상 있으면 내용마다 조각을 하나씩 만듭니다.
  예: "배송은 빨랐는데 포장이 엉망이었어요" → ["배송은 빨랐다", "포장이 엉망이었어요"]
- 내용이 하나면 조각도 하나입니다. 답을 그대로 씁니다.
- 조각은 답에 있는 말로 씁니다. 없는 내용을 보태지 않습니다. 오타는 고치지 않습니다.
- "없음", "모르겠어요"처럼 내용이 없는 답은 조각을 빈 목록으로 둡니다.
- 아래 형식의 JSON만 출력합니다. 설명은 쓰지 않습니다.

{"items": [{"id": "답 번호", "chunks": ["조각", "조각"]}]}"""


def read_json(bucket, key, default=None):
    try:
        body = client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
        return json.loads(body)
    except client("s3").exceptions.NoSuchKey:
        return default


def write_json(bucket, key, data):
    client("s3").put_object(
        Bucket=bucket, Key=key,
        Body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json; charset=utf-8",
    )


def is_empty(answer):
    text = answer.strip()
    return text in EMPTY_ANSWERS or len(text) < 2


def split_answers(answers, questions):
    """답 목록을 생성 모델에 보내 내용별 조각으로 나눈다. answers: [(답 번호, 문항 번호, 답)]"""
    lines = [f'{aid}\t[{questions[qid]["short"]}] {text}' for aid, qid, text in answers]
    prompt = "아래 답을 조각으로 나눠 주세요. 한 줄에 답 하나이고, 형식은 '답 번호<탭>[문항] 답'입니다.\n\n" + "\n".join(lines)
    text, usage = common.chat(prompt, system=SPLIT_SYSTEM, max_tokens=4096)
    result = {}
    try:
        for item in common.parse_json(text).get("items", []):
            chunks = [c.strip() for c in item.get("chunks", []) if isinstance(c, str) and c.strip()]
            result[str(item.get("id"))] = chunks
    except (ValueError, AttributeError):
        log("split_parse_failed", answers=len(answers))
    return result, usage


def process_group(rows, questions, subjective):
    """응답자 묶음 하나를 처리한다: 나누기 → 임베딩 → 저장."""
    answers, original = [], {}
    for row in rows:
        for qid in subjective:
            text = (row.get(qid) or "").strip()
            if not is_empty(text):
                aid = f'{row["respondent_id"]}#{qid}'
                answers.append((aid, qid, text))
                original[aid] = (row, qid, text)
    stats = {"answers": len(answers), "chunks": 0, "fallback": 0, "tokens_in": 0, "tokens_out": 0}
    chunk_counts = {row["respondent_id"]: {} for row in rows}
    if not answers:
        return stats, chunk_counts

    split, usage = split_answers(answers, questions)
    stats["tokens_in"], stats["tokens_out"] = usage["in"], usage["out"]

    vectors = []
    for aid, (row, qid, text) in original.items():
        if aid in split:
            chunks = split[aid]              # 빈 목록이면 내용 없는 답으로 본다
        else:
            chunks = [text]                  # 모델이 빠뜨린 답은 통째로 조각 하나
            stats["fallback"] += 1
        # 조각이 원래 답보다 훨씬 길면 모델이 내용을 보탠 것이므로 원래 답을 쓴다.
        chunks = [c if len(c) <= len(text) + 10 else text for c in chunks][:4]
        question = questions[qid]
        for n, chunk in enumerate(chunks):
            metadata = {k: v for k, v in row.items() if k not in subjective}
            metadata.update({
                "question_id": qid,
                "question_no": question["no"],
                "chunk_text": chunk,
                "answer_text": text,
            })
            vectors.append({
                "key": f"{aid}#{n}",
                "data": {"float32": common.embed(f'{question["text"]}\n{chunk}')},
                "metadata": metadata,
            })
        if chunks:
            chunk_counts[row["respondent_id"]][qid] = len(chunks)

    for start in range(0, len(vectors), 400):
        client("s3vectors").put_vectors(indexArn=common.VECTOR_INDEX_ARN, vectors=vectors[start:start + 400])
    stats["chunks"] = len(vectors)
    return stats, chunk_counts


def find_source(event):
    """어느 버킷의 어느 파일을 처리할지 정한다. (파일 업로드 알림 또는 이어서 처리 요청)"""
    if "Records" in event:
        record = event["Records"][0]["s3"]
        return record["bucket"]["name"], urllib.parse.unquote_plus(record["object"]["key"]), 1
    return event["bucket"], event["key"], int(event.get("round", 1))


def handler(event, context):
    started = time.time()
    bucket, key, round_no = find_source(event)
    folder = key.rsplit("/", 1)[0]
    survey = read_json(bucket, f"{folder}/questions.json")
    if survey is None:
        raise RuntimeError(f"{folder}/questions.json 파일이 없습니다. 문항 정의 파일을 먼저 올려 주세요.")
    questions = {q["id"]: q for q in survey["questions"]}
    subjective = [q["id"] for q in survey["questions"] if q["type"] == "subjective"]

    body = client("s3").get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(body)))

    state = read_json(bucket, STATE_KEY, {"done": {}, "totals": {}})
    done = state["done"]                      # 응답자 번호 → 문항별 조각 수
    todo = [row for row in rows if row["respondent_id"] not in done]
    done_before = len(done)
    log("ingest_start", file=key, round=round_no, rows=len(rows), already_done=len(done), todo=len(todo))

    totals = state.get("totals") or {}
    for name in ("answers", "chunks", "fallback", "tokens_in", "tokens_out", "failed_groups"):
        totals.setdefault(name, 0)
    groups = [todo[i:i + GROUP_SIZE] for i in range(0, len(todo), GROUP_SIZE)]
    failed, stopped_early = 0, False

    def save_state():
        state["totals"] = totals
        state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        write_json(bucket, STATE_KEY, state)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        position = 0
        while position < len(groups):
            if context.get_remaining_time_in_millis() < SAFETY_SECONDS * 1000:
                stopped_early = True
                break
            batch = groups[position:position + WORKERS]
            position += len(batch)
            futures = {pool.submit(process_group, group, questions, subjective): group for group in batch}
            for future in as_completed(futures):
                try:
                    stats, chunk_counts = future.result()
                except Exception as error:  # 묶음 하나가 실패해도 나머지는 계속 처리한다.
                    failed += 1
                    log("ingest_group_failed", error=type(error).__name__, message=str(error)[:300])
                    continue
                done.update(chunk_counts)
                for name, value in stats.items():
                    totals[name] += value
            save_state()

    totals["failed_groups"] = failed
    # 응답자 표 파일: 프로필 + 객관식 답 + 문항별 조각 수. 질문 처리 Lambda가 인원수 계산에 쓴다.
    table = [
        {**{k: v for k, v in row.items() if k not in subjective}, "chunks": done.get(row["respondent_id"], {})}
        for row in rows if row["respondent_id"] in done
    ]
    write_json(bucket, TABLE_KEY, table)
    write_json(bucket, SURVEY_KEY, survey)
    remaining = len(rows) - len(done)
    state["complete"] = remaining == 0
    state["respondents"] = len(done)
    state["source"] = key
    save_state()

    seconds = round(time.time() - started, 1)
    log("ingest_end", round=round_no, seconds=seconds, respondents=len(done), remaining=remaining,
        stopped_early=stopped_early, **totals)

    if remaining and round_no < MAX_ROUNDS and len(done) > done_before:
        # 남은 응답자가 있으면 자기 자신을 다시 불러 이어서 처리한다.
        # 이번 실행에서 하나도 처리하지 못했다면(모델 호출 거부 등) 반복하지 않고 멈춘다.
        client("lambda").invoke(
            FunctionName=context.function_name, InvocationType="Event",
            Payload=json.dumps({"bucket": bucket, "key": key, "round": round_no + 1}).encode(),
        )
    return {"respondents": len(done), "remaining": remaining, "seconds": seconds, **totals}
