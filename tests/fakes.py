"""AWS 없이 흐름을 확인하기 위한 가짜 서비스. (S3, S3 Vectors, Bedrock을 흉내 낸다)"""

import hashlib
import io
import json
import math
import re


class NoSuchKey(Exception):
    pass


class FakeS3:
    class exceptions:
        NoSuchKey = NoSuchKey

    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, **_):
        self.objects[(Bucket, Key)] = Body if isinstance(Body, bytes) else Body.encode("utf-8")

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise NoSuchKey(Key)
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def list_objects_v2(self, Bucket, Prefix="", MaxKeys=1000):
        keys = [k for (b, k) in self.objects if b == Bucket and k.startswith(Prefix)]
        return {"KeyCount": min(len(keys), MaxKeys)}


def matches(metadata, flt):
    if not flt:
        return True
    if "$and" in flt:
        return all(matches(metadata, part) for part in flt["$and"])
    for field, cond in flt.items():
        if "$in" in cond and metadata.get(field) not in cond["$in"]:
            return False
        if "$eq" in cond and metadata.get(field) != cond["$eq"]:
            return False
    return True


class FakeVectors:
    """조건을 먼저 적용하고 가까운 순서로, 100개씩 나눠 돌려준다."""

    def __init__(self):
        self.vectors = {}
        self.query_calls = 0

    def put_vectors(self, indexArn, vectors):
        assert len(vectors) <= 500
        for v in vectors:
            assert len(v["metadata"]) <= 50
            self.vectors[v["key"]] = v

    def get_index(self, indexArn):
        return {"index": {"indexName": "responses", "dimension": 64, "distanceMetric": "cosine", "indexMode": "ENHANCED"}}

    def query_vectors(self, indexArn, queryVector, topK, filter=None, returnMetadata=False,
                      returnDistance=False, nextToken=None):
        self.query_calls += 1
        q = queryVector["float32"]
        rows = []
        for v in self.vectors.values():
            if matches(v["metadata"], filter):
                d = v["data"]["float32"]
                rows.append((1 - sum(a * b for a, b in zip(q, d)), v))
        rows.sort(key=lambda r: r[0])
        rows = rows[:topK]
        start = int(nextToken or 0)
        page = rows[start:start + 100]
        out = {"vectors": [{"key": v["key"], "distance": dist, "metadata": v["metadata"]} for dist, v in page],
               "distanceMetric": "cosine"}
        if start + 100 < len(rows):
            out["nextToken"] = str(start + 100)
        return out


def fake_embed(text, dim=64):
    """글자 두 개씩 묶어 세는 단순 벡터. 같은 글자가 많이 겹칠수록 가깝다."""
    vec = [0.0] * dim
    text = text.split("\n")[-1].replace(" ", "")
    for i in range(len(text) - 1):
        h = int(hashlib.md5(text[i:i + 2].encode()).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


REFUND_WORDS = ("환불", "반품", "돌려", "취소", "되돌려", "바꾸는")
LATE_WORDS = ("느려", "느림", "늦", "걸렸", "걸려", "기다", "밀렸", "지연")


def topic_words(topic):
    if "환불" in topic or "반품" in topic:
        return REFUND_WORDS
    if "배송" in topic:
        return LATE_WORDS
    return ("@@없는말@@",)


class FakeBedrock:
    def __init__(self):
        self.calls = {"split": 0, "interpret": 0, "confirm": 0, "answer": 0, "embed": 0}
        self.wrong_numbers = 0      # 답변에서 숫자를 일부러 틀리게 쓰는 횟수
        self.reject_thinking = False

    def invoke_model(self, modelId, body):
        self.calls["embed"] += 1
        text = json.loads(body)["inputText"]
        return {"body": io.BytesIO(json.dumps({"embedding": fake_embed(text)}).encode())}

    def converse(self, modelId, messages, inferenceConfig, system=None, additionalModelRequestFields=None):
        if additionalModelRequestFields and self.reject_thinking:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "ValidationException", "Message": "thinking"}}, "Converse")
        prompt = messages[0]["content"][0]["text"]
        sys_text = system[0]["text"] if system else ""
        if "조각으로 나눕니다" in sys_text:
            self.calls["split"] += 1
            items = []
            for line in prompt.split("\n"):
                if "\t" not in line:
                    continue
                aid, rest = line.split("\t", 1)
                text = rest.split("] ", 1)[1]
                parts = [p.strip() for p in re.split(r"(?<=는데) |\. 또 | 그리고 하나 더, | 그리고 ", text) if p.strip()]
                items.append({"id": aid, "chunks": parts})
            out = "```json\n" + json.dumps({"items": items}, ensure_ascii=False) + "\n```"
        elif "세 가지로 나눕니다" in sys_text:
            self.calls["interpret"] += 1
            question = prompt.split("[이번 질문]\n")[1]
            conditions, topic = {}, ""
            if "그중" in question and "해석: " in prompt:
                prev = json.loads(prompt.split("해석: ")[-1].split("\n")[0])
                conditions, topic = prev.get("conditions", {}), prev.get("topic", "")
            for value, field in (("30대", "age_group"), ("20대", "age_group"), ("직장인", "job"),
                                 ("여성", "gender"), ("화성인", "job")):
                if value in question:
                    conditions.setdefault(field, []).append(value)
            if "환불" in question:
                topic = "환불 과정이 불편했다"
            elif "배송" in question:
                topic = "배송이 느리다"
            elif "경쟁사" in question:
                topic = "경쟁사 가격"
            out = json.dumps({"conditions": conditions, "topic": topic, "question_ids": []}, ensure_ascii=False)
        elif "가려내는" in sys_text:
            self.calls["confirm"] += 1
            words = topic_words(prompt.split("\n")[0])
            match = []
            for line in prompt.split("\n"):
                m = re.match(r"(\d+)\. \[[^\]]*\] (.*)", line)
                if m and any(w in m.group(2) for w in words) and "빠" not in m.group(2):
                    match.append(int(m.group(1)))
            out = "해당하는 번호입니다.\n" + json.dumps({"match": match})
        elif not sys_text:
            out = "연결 확인"
        else:
            self.calls["answer"] += 1
            total = int(re.search(r"전체 인원: (\d+)명", prompt).group(1))
            count = int(re.search(r"해당 인원: (\d+)명", prompt).group(1))
            target = re.search(r"대상: (.*)", prompt).group(1)
            if self.wrong_numbers > 0:
                self.wrong_numbers -= 1
                count += 3
            out = f"{target} {total}명 중 {count}명이 해당 내용을 말했습니다. 처리 기간이 길다는 의견이 있었습니다 [1]."
        return {"output": {"message": {"content": [{"text": out}]}}, "usage": {"inputTokens": 100, "outputTokens": 20}}


class FakeLambda:
    def __init__(self):
        self.invocations = []

    def invoke(self, FunctionName, InvocationType, Payload):
        self.invocations.append(json.loads(Payload))


class FakeContext:
    function_name = "jiro-rag-ingest"

    def __init__(self, remaining_ms=900000):
        self.remaining_ms = remaining_ms

    def get_remaining_time_in_millis(self):
        return self.remaining_ms
