"""배포된 챗봇이 정답을 얼마나 찾아내는지 잰다.

  python3 scripts/evaluate.py https://<화면 주소>

data/labels.json 에 답마다 적어 둔 주제(정답)와, 챗봇이 찾아낸 응답자를 비교한다.
찾아낸 비율 = 정답 응답자 중 챗봇이 찾은 비율, 맞은 비율 = 챗봇이 찾은 응답자 중 정답인 비율.
"""

import json
import os
import sys
import time
import urllib.request

QUESTIONS = {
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


def main():
    site = sys.argv[1].rstrip("/")
    path = os.path.join(os.path.dirname(__file__), "..", "data", "labels.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    names, labels = data["topics"], data["labels"]
    print(f'{"주제":<14}{"정답":>6}{"찾음":>6}{"찾아낸 비율":>10}{"맞은 비율":>10}{"확인 조각":>12}{"시간":>8}')
    for topic, question in QUESTIONS.items():
        truth = {rid for rid, answers in labels.items() if any(topic in ts for ts in answers.values())}
        request = urllib.request.Request(site + "/api/ask", data=json.dumps({"question": question}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        started = time.time()
        with urllib.request.urlopen(request, timeout=40) as response:
            result = json.load(response)
        found = {m["respondent_id"] for m in result.get("matches", [])}
        hit = len(found & truth)
        recall = hit / len(truth) if truth else 0
        precision = hit / len(found) if found else 0
        scope = result.get("scope", {})
        print(f'{names[topic]:<14}{len(truth):>6}{result.get("count", 0):>6}{recall:>10.0%}{precision:>10.0%}'
              f'{scope.get("checked", 0):>6}/{scope.get("chunks", 0):<6}{time.time() - started:>6.1f}s  {scope.get("stop_reason", "")}')


if __name__ == "__main__":
    main()
