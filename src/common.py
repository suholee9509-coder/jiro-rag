"""두 Lambda(적재, 질문 처리)가 함께 쓰는 기능: AWS 연결, 임베딩, 생성 모델 호출, 로그."""

import json
import os
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "ap-northeast-2")
GENERATION_MODEL_ID = os.environ.get("GENERATION_MODEL_ID", "")
EMBEDDING_MODEL_ID = os.environ.get("EMBEDDING_MODEL_ID", "")
EMBEDDING_DIMENSION = int(os.environ.get("EMBEDDING_DIMENSION", "1024"))
VECTOR_INDEX_ARN = os.environ.get("VECTOR_INDEX_ARN", "")

# 호출 한도에 걸리면 SDK가 간격을 늘려 가며 다시 시도한다.
_CONFIG = Config(
    retries={"max_attempts": 6, "mode": "adaptive"},
    max_pool_connections=32,
    connect_timeout=5,
    read_timeout=25,
)
_clients = {}
_state = {"thinking_field": True}


def client(name):
    """같은 실행 환경에서는 한 번 만든 연결을 다시 쓴다."""
    if name not in _clients:
        _clients[name] = boto3.client(name, region_name=REGION, config=_CONFIG)
    return _clients[name]


def log(event, **fields):
    """CloudWatch Logs에 한 줄짜리 JSON으로 남긴다. 응답 원문은 넣지 않는다."""
    print(json.dumps({"event": event, **fields}, ensure_ascii=False))


def embed(text):
    """글을 숫자 목록(벡터)으로 바꾼다."""
    body = {"inputText": text, "dimensions": EMBEDDING_DIMENSION, "normalize": True}
    response = client("bedrock-runtime").invoke_model(
        modelId=EMBEDDING_MODEL_ID, body=json.dumps(body)
    )
    return json.loads(response["body"].read())["embedding"]


def chat(prompt, system=None, max_tokens=1024):
    """생성 모델에 글을 보내고 답 글과 사용한 토큰 수를 돌려받는다."""
    kwargs = {
        "modelId": GENERATION_MODEL_ID,
        "messages": [{"role": "user", "content": [{"text": prompt}]}],
        # 같은 질문에 같은 답이 나오도록 무작위성을 0으로 둔다.
        "inferenceConfig": ({"maxTokens": max_tokens} if _state.get("plain")
                            else {"maxTokens": max_tokens, "temperature": 0}),
    }
    if system:
        kwargs["system"] = [{"text": system}]
    # Haiku 5.5는 답하기 전에 생각하는 기능이 기본으로 켜져 있다.
    # 판정·정리처럼 단순한 일에는 끄고 쓴다 (속도와 비용).
    use_thinking_field = "haiku-5" in GENERATION_MODEL_ID and _state["thinking_field"]
    if use_thinking_field:
        kwargs["additionalModelRequestFields"] = {"thinking": {"type": "disabled"}}
    try:
        response = client("bedrock-runtime").converse(**kwargs)
    except ClientError as error:
        if error.response["Error"]["Code"] == "ValidationException" and not _state.get("plain"):
            # 이 모델이 위 설정(생각 끄기, 무작위성 0)을 받지 않으면 빼고 다시 보낸다.
            _state["thinking_field"] = False
            _state["plain"] = True
            kwargs.pop("additionalModelRequestFields", None)
            kwargs["inferenceConfig"] = {"maxTokens": max_tokens}
            response = client("bedrock-runtime").converse(**kwargs)
        else:
            raise
    blocks = response["output"]["message"]["content"]
    text = next((b["text"] for b in blocks if "text" in b), "").strip()
    usage = response.get("usage", {})
    return text, {"in": usage.get("inputTokens", 0), "out": usage.get("outputTokens", 0)}


def parse_json(text):
    """모델 답에서 JSON 부분만 꺼낸다. 앞뒤에 설명이나 코드 표시가 붙어도 읽는다."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("모델 답에서 JSON을 찾지 못했습니다.")
    return json.loads(text[start:end + 1])


class Timer:
    """단계별로 걸린 시간을 잰다."""

    def __init__(self):
        self.started = time.perf_counter()
        self.last = self.started
        self.steps = {}

    def mark(self, name):
        now = time.perf_counter()
        self.steps[name] = round((now - self.last) * 1000)
        self.last = now

    def elapsed(self):
        return time.perf_counter() - self.started
