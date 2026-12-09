"""배포된 챗봇에 시험 요청을 보내 트래픽을 만들고, 답변 품질을 정답표와 대조한다 (4주차).

  python3 scripts/traffic.py                 # 화면 주소를 CloudFormation에서 읽는다
  python3 scripts/traffic.py https://<주소>   # 주소를 직접 줄 때

보내는 요청
  1) 기본 확인      : 연결 확인, 설문 정보
  2) 주제 질문 10개 : 정답표(data/labels.json)와 대조해 찾아낸 비율, 맞은 비율, 출처가 정답인지 확인
  3) 조건 질문      : 나이대·직업군 등으로 좁혀 묻기
  4) 이어 묻기      : 앞 질문의 조건과 내용을 이어받는지
  5) 근거 없는 질문 : 안내 문구가 나오는지
  6) 잘못된 요청    : 빈 질문, 깨진 형식, 없는 경로 (오류 응답과 로그 확인용)
  7) 동시 요청      : 가벼운 질문 12개를 한꺼번에, 무거운 질문 3개를 한꺼번에

결과는 화면에 표로 찍고 traffic_result.json 에 저장한다. 정답표는 이 스크립트만 읽고 서비스는 읽지 않는다.
"""

import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

TOPICS = {
    "delivery_late": "배송이 느리다고 한 사람이 얼마나 돼?",
    "packaging_bad": "포장 상태가 안 좋았다고 한 사람은?",
    "refund_hard": "환불이나 반품이 불편하다고 한 사람은?",
    "cs_bad": "고객센터 응대에 불만이 있는 사람은?",
    "price_high": "가격이 비싸다고 한 사람은?",
    "app_bug": "앱이 느리거나 오류가 난다고 한 사람은?",
    "quality_bad": "상품 품질에 실망했다고 한 사람은?",
    "search_hard": "원하는 상품을 찾기 어렵다고 한 사람은?",
    "coupon_bad": "쿠폰이나 혜택이 아쉽다고 한 사람은?",
    "stock_out": "품절이 잦다고 한 사람은?",
}
# (질문, 조건 함수, 주제) — 조건이 걸린 범위 안에서 정답표와 대조한다.
CONDITIONS = [
    ("20대 학생 중에 가격이 비싸다고 한 사람은?", lambda r: r["age_group"] == "20대" and r["job"] == "학생", "price_high"),
    ("30대 직장인 중에 환불이 불편하다고 한 사람은?", lambda r: r["age_group"] == "30대" and r["job"] == "직장인", "refund_hard"),
    ("50대 이상 중에 앱이 느리거나 오류가 난다고 한 사람은?", lambda r: r["age_group"] == "50대 이상", "app_bug"),
    ("여성 응답자 중에 포장 상태가 안 좋았다고 한 사람은?", lambda r: r["gender"] == "여성", "packaging_bad"),
    ("이용 기간이 3년 이상인 사람 중에 품절이 잦다고 한 사람은?", lambda r: r["usage_period"] == "3년 이상", "stock_out"),
]
FOLLOW_UPS = [
    ("배송이 느리다고 한 사람이 얼마나 돼?", "그중 30대 여성은?",
     lambda r: r["age_group"] == "30대" and r["gender"] == "여성", "delivery_late"),
    ("40대 중에 고객센터 응대에 불만이 있는 사람은?", "그중 남성은?",
     lambda r: r["age_group"] == "40대" and r["gender"] == "남성", "cs_bad"),
]
NO_EVIDENCE = ["드론 배송에 대해 말한 사람 있어?", "해외 직구 관세가 비싸다고 한 사람은?", "매장 주차가 불편하다고 한 사람은?"]
GREETINGS = ["안녕하세요", "고마워"]


def site_url():
    if len(sys.argv) > 1:
        return sys.argv[1].rstrip("/")
    out = subprocess.run(
        ["aws", "cloudformation", "describe-stacks", "--stack-name", "jiro-rag", "--region", "ap-northeast-2",
         "--query", "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue", "--output", "text"],
        capture_output=True, text=True, check=True).stdout.strip()
    return out.rstrip("/")


def call(site, method, path, body=None, raw=None, timeout=40):
    """요청 한 건. (응답 코드, 본문, 걸린 초)를 돌려준다. 오류 응답도 그대로 돌려준다."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(site + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data is not None else {})
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, text = response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        status, text = error.code, error.read().decode("utf-8", "replace")
    except Exception as error:  # 시간 초과 등
        return 0, {"message": f"{type(error).__name__}: {error}"}, round(time.time() - started, 1)
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = {"message": text[:200]}
    return status, parsed, round(time.time() - started, 1)


def ask(site, question, history=None):
    return call(site, "POST", "/api/ask", {"question": question, "history": history or []})


def check_answer(result):
    """답변 속 숫자와 출처 번호가 서버가 돌려준 값과 맞는지 본다."""
    answer, count, total = result.get("answer", ""), result.get("count"), result.get("total")
    unique = len({m["respondent_id"] for m in result.get("matches", [])})
    numbers = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?=명)", answer)}
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", answer)}
    source_numbers = {s["n"] for s in result.get("sources", [])}
    return {
        "count_matches_list": count == unique or len(result.get("matches", [])) >= 300,
        "numbers_in_answer_ok": numbers <= {count, total},
        "citations_ok": bool(cited) and cited <= source_numbers,
    }


def main():
    site = site_url()
    with open(os.path.join(HERE, "..", "data", "labels.json"), encoding="utf-8") as f:
        labels = json.load(f)
    names, labels = labels["topics"], labels["labels"]
    import csv
    with open(os.path.join(HERE, "..", "data", "responses.csv"), encoding="utf-8") as f:
        rows = {r["respondent_id"]: r for r in csv.DictReader(f)}

    def truth(topic, cond=lambda r: True):
        return {rid for rid, answers in labels.items()
                if cond(rows[rid]) and any(topic in ts for ts in answers.values())}

    records, started_all = [], time.time()

    def record(group, question, status, body, seconds, extra=None):
        row = {"group": group, "question": question, "status": status, "seconds": seconds,
               "kind": body.get("kind"), "count": body.get("count"), "total": body.get("total"),
               "checked": (body.get("scope") or {}).get("checked"), "chunks": (body.get("scope") or {}).get("chunks"),
               "stop": (body.get("scope") or {}).get("stop_reason"),
               "conditions": (body.get("interpretation") or {}).get("conditions"),
               "answer": body.get("answer"), "message": body.get("message"),
               "timing_ms": body.get("timing_ms")}
        row.update(extra or {})
        records.append(row)
        return row

    def compare(body, truth_set):
        found = {m["respondent_id"] for m in body.get("matches", [])}
        hit = len(found & truth_set)
        sources = body.get("sources", [])
        good_sources = sum(1 for s in sources if s["respondent_id"] in truth_set)
        return {"truth": len(truth_set), "found": len(found), "hit": hit,
                "recall": round(hit / len(truth_set), 2) if truth_set else None,
                "precision": round(hit / len(found), 2) if found else None,
                "sources": len(sources), "sources_correct": good_sources, **check_answer(body)}

    print(f"대상: {site}\n")
    print("1) 기본 확인")
    for path in ("/api/health", "/api/survey"):
        status, body, seconds = call(site, "GET", path)
        record("기본", path, status, body, seconds)
        print(f"   {path:<14} {status}  {seconds}s  {'ok=' + str(body.get('ok')) if 'ok' in body else ''}")

    print("\n2) 주제 질문 10개 (정답표와 대조)")
    print(f'   {"주제":<12}{"정답":>5}{"찾음":>5}{"찾아낸":>7}{"맞은":>6}{"출처":>6}{"숫자":>5}{"확인/전체":>12}{"시간":>7}  멈춘 이유')
    for topic, question in TOPICS.items():
        status, body, seconds = ask(site, question)
        if status != 200 or body.get("kind") != "answer":
            record("주제", question, status, body, seconds, {"topic": topic})
            print(f"   {names[topic]:<12} 응답 {status} / {body.get('kind') or body.get('message')}")
            continue
        c = compare(body, truth(topic))
        record("주제", question, status, body, seconds, {"topic": topic, **c})
        print(f'   {names[topic]:<12}{c["truth"]:>5}{c["found"]:>5}{c["recall"]:>7.0%}{c["precision"]:>6.0%}'
              f'{c["sources_correct"]:>4}/{c["sources"]}{"O" if c["numbers_in_answer_ok"] else "X":>5}'
              f'{body["scope"]["checked"]:>6}/{body["scope"]["chunks"]:<5}{seconds:>6}s  {body["scope"]["stop_reason"]}')

    print("\n3) 조건으로 좁혀 묻기")
    for question, cond, topic in CONDITIONS:
        status, body, seconds = ask(site, question)
        scope_truth = sum(1 for r in rows.values() if cond(r))
        c = compare(body, truth(topic, cond)) if body.get("kind") == "answer" else {}
        record("조건", question, status, body, seconds, {"topic": topic, "scope_truth": scope_truth, **c})
        print(f'   {question}\n      → {body.get("kind")}  {body.get("count")}/{body.get("total")}명 '
              f'(정답 {len(truth(topic, cond))}/{scope_truth}명)  조건 {body.get("interpretation", {}).get("conditions")}  {seconds}s')

    print("\n4) 이어서 묻기")
    for first, second, cond, topic in FOLLOW_UPS:
        status, body, seconds = ask(site, first)
        record("이어 묻기(앞)", first, status, body, seconds)
        history = [{"question": first, "interpretation": body.get("interpretation")}]
        status, body, seconds = ask(site, second, history)
        scope_truth = sum(1 for r in rows.values() if cond(r))
        c = compare(body, truth(topic, cond)) if body.get("kind") == "answer" else {}
        record("이어 묻기(뒤)", f"{first} → {second}", status, body, seconds, {"topic": topic, "scope_truth": scope_truth, **c})
        print(f'   {first} → {second}\n      → {body.get("kind")}  {body.get("count")}/{body.get("total")}명 '
              f'(정답 {len(truth(topic, cond))}/{scope_truth}명)  조건 {body.get("interpretation", {}).get("conditions")}  {seconds}s')

    print("\n5) 근거 없는 질문, 인사말")
    for question in NO_EVIDENCE + GREETINGS:
        status, body, seconds = ask(site, question)
        record("근거 없음" if question in NO_EVIDENCE else "인사말", question, status, body, seconds)
        print(f'   {question:<28} → {body.get("kind")}  확인 {(body.get("scope") or {}).get("checked")}개  {seconds}s')

    print("\n6) 잘못된 요청")
    bad = [
        ("빈 질문", "POST", "/api/ask", {"question": "   "}, None),
        ("깨진 형식", "POST", "/api/ask", None, b"{question: "),
        ("목록을 보냄", "POST", "/api/ask", None, b"[1, 2, 3]"),
        ("없는 경로", "GET", "/api/unknown", None, None),
        ("GET으로 질문", "GET", "/api/ask", None, None),
        ("500자 넘는 질문", "POST", "/api/ask", {"question": "배송이 느리다고 한 사람은? " * 60}, None),
    ]
    for name, method, path, body, raw in bad:
        status, parsed, seconds = call(site, method, path, body, raw)
        record("잘못된 요청", name, status, parsed, seconds)
        print(f'   {name:<14} → {status}  {parsed.get("message") or parsed.get("kind")}  {seconds}s')

    print("\n7) 동시 요청")
    light = ["드론 배송에 대해 말한 사람 있어?"] * 12
    heavy = [TOPICS["delivery_late"], TOPICS["cs_bad"], TOPICS["quality_bad"]]
    for name, questions in (("가벼운 질문 12개 동시", light), ("무거운 질문 3개 동시", heavy)):
        t0 = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(questions)) as pool:
            results = list(pool.map(lambda q: ask(site, q), questions))
        statuses = {}
        for (status, body, seconds), question in zip(results, questions):
            statuses[status] = statuses.get(status, 0) + 1
            record(name, question, status, body, seconds)
        times = sorted(seconds for _, _, seconds in results)
        print(f'   {name}: 응답 코드 {statuses}  가장 빠름 {times[0]}s / 가장 느림 {times[-1]}s  (전체 {round(time.time() - t0, 1)}s)')

    # 요약
    topic_rows = [r for r in records if r["group"] == "주제" and r.get("recall") is not None]
    answered = [r for r in records if r.get("kind") == "answer"]
    print("\n== 요약")
    print(f"   보낸 요청 {len(records)}건, 걸린 시간 {round(time.time() - started_all)}초")
    by_status = {}
    for r in records:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    print(f"   응답 코드별: {dict(sorted(by_status.items()))}")
    if topic_rows:
        print(f'   주제 {len(topic_rows)}개 평균: 찾아낸 비율 {sum(r["recall"] for r in topic_rows) / len(topic_rows):.0%}, '
              f'맞은 비율 {sum(r["precision"] for r in topic_rows) / len(topic_rows):.0%}')
        print(f'   출처가 정답인 비율: {sum(r["sources_correct"] for r in topic_rows)}/{sum(r["sources"] for r in topic_rows)}')
    checked = [r for r in records if "numbers_in_answer_ok" in r]
    if checked:
        print(f'   답변 속 인원수가 코드 계산과 같음: {sum(r["numbers_in_answer_ok"] for r in checked)}/{len(checked)}, '
              f'출처 번호가 실제 출처 안에 있음: {sum(r["citations_ok"] for r in checked)}/{len(checked)}')
    if answered:
        seconds = sorted(r["seconds"] for r in answered)
        print(f"   답변이 나온 질문 {len(answered)}건 시간: 중간값 {seconds[len(seconds) // 2]}s, 가장 느림 {seconds[-1]}s")
    stops = {}
    for r in records:
        if r.get("stop"):
            stops[r["stop"]] = stops.get(r["stop"], 0) + 1
    print(f"   멈춘 이유: {stops}")
    out = os.path.join(os.getcwd(), "traffic_result.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"site": site, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "records": records}, f, ensure_ascii=False, indent=1)
    print(f"\n자세한 결과: {out}")


if __name__ == "__main__":
    main()
