"""AWS 없이 화면을 확인하는 개발용 서버.

  python3 scripts/dev_server.py        → http://localhost:8765

화면 파일(web/)을 그대로 내보내고, /api/* 요청은 질문 처리 Lambda 코드로 보낸다.
AWS 서비스는 tests/fakes.py 의 가짜로 대신하므로, 답의 품질이 아니라 화면과 흐름만 볼 수 있다.
"""

import csv
import io
import json
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.update({"DOCS_BUCKET": "docs", "VECTOR_INDEX_ARN": "arn:index", "EMBEDDING_DIMENSION": "64",
                   "GENERATION_MODEL_ID": "global.anthropic.claude-haiku-5-5", "EMBEDDING_MODEL_ID": "amazon.titan-embed-text-v2:0"})

import common  # noqa: E402
import fakes  # noqa: E402
from ingest import app as ingest  # noqa: E402
from query import app as query  # noqa: E402


def prepare(rows=400):
    s3 = fakes.FakeS3()
    common._clients.update({"s3": s3, "s3vectors": fakes.FakeVectors(), "bedrock-runtime": fakes.FakeBedrock(), "lambda": fakes.FakeLambda()})
    data = os.path.join(ROOT, "data")
    with open(os.path.join(data, "questions.json"), "rb") as f:
        s3.put_object(Bucket="docs", Key="raw/shop/questions.json", Body=f.read())
    with open(os.path.join(data, "responses.csv"), encoding="utf-8") as f:
        sample = list(csv.DictReader(f))[:rows]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(sample[0]))
    writer.writeheader()
    writer.writerows(sample)
    s3.put_object(Bucket="docs", Key="raw/shop/responses.csv", Body=out.getvalue().encode("utf-8"))
    event = {"Records": [{"s3": {"bucket": {"name": "docs"}, "object": {"key": "raw/shop/responses.csv"}}}]}
    print(ingest.handler(event, fakes.FakeContext()))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.join(ROOT, "web"), **kwargs)

    def api(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8") if length else None
        result = query.handler({"path": self.path.split("?")[0], "httpMethod": method, "body": body}, None)
        data = result["body"].encode("utf-8")
        self.send_response(result["statusCode"])
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        return self.api("GET") if self.path.startswith("/api/") else super().do_GET()

    def do_POST(self):
        return self.api("POST")


if __name__ == "__main__":
    prepare()
    print("http://localhost:8765")
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
