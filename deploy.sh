#!/usr/bin/env bash
# AWS 자원을 만들고, 화면을 올리고, 연결을 확인한 뒤, 가상 설문 데이터를 적재하고 질문 한 건을 실행한다.
#
# 사용: ./deploy.sh                 (알림 없이)
#       ./deploy.sh me@example.com  (예산·오류 알림을 이 메일로 받기)
#
# 환경 변수(선택)
#   MODEL=...   생성 모델을 바꿀 때. 예: MODEL=global.anthropic.claude-haiku-4-5-20251001-v1:0 ./deploy.sh
#   REINGEST=1  이미 적재가 끝났어도 설문 파일을 다시 올릴 때
set -euo pipefail

STACK="jiro-rag"
REGION="ap-northeast-2"
EMAIL="${1:-}"
SURVEY="shop-2026"

output() {
  aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

echo "1/5 최신 AWS SDK 준비 (Lambda에 함께 올릴 boto3)"
rm -rf build/layer && mkdir -p build/layer/python
python3 -m pip install --quiet --upgrade boto3 --target build/layer/python \
  --python-version 3.13 --implementation cp --only-binary=:all: --platform manylinux2014_aarch64
rm -rf build/layer/python/bin build/layer/python/*.dist-info/RECORD
echo "   boto3 $(ls build/layer/python | sed -n 's/^boto3-\(.*\)\.dist-info$/\1/p')"

echo "2/5 AWS 자원 만들기·갱신"
OVERRIDES="BudgetEmail=$EMAIL"
if [ -n "${MODEL:-}" ]; then OVERRIDES="$OVERRIDES GenerationModelId=$MODEL"; fi
sam deploy --parameter-overrides $OVERRIDES

WEB="$(output WebBucketName)"
DOCS="$(output DocsBucketName)"
SITE="$(output SiteUrl)"

echo "3/5 화면 파일 올리기"
aws s3 sync web/ "s3://$WEB/" --delete --cache-control "no-cache" --region "$REGION" --only-show-errors

echo "4/5 연결 확인"
HEALTH="$(curl -s "$SITE/api/health")"
echo "$HEALTH" | python3 -c "
import json, sys
d = json.load(sys.stdin)
for c in d['checks']:
    print('  ', '정상' if c['ok'] else '실패', c['label'], json.dumps(c['detail'], ensure_ascii=False)[:200])
"
if [ "$(echo "$HEALTH" | python3 -c "import json,sys; print(json.load(sys.stdin)['ok'])")" != "True" ]; then
  echo
  echo "연결 확인에 실패한 항목이 있어 데이터 적재를 시작하지 않았습니다."
  echo "생성 모델 호출이 실패했다면 다른 모델로 다시 실행해 보세요:"
  echo "  MODEL=global.anthropic.claude-haiku-4-5-20251001-v1:0 ./deploy.sh $EMAIL"
  echo "화면 주소: $SITE"
  exit 1
fi

echo "5/5 가상 설문 데이터 올리기와 적재"
state() { aws s3 cp "s3://$DOCS/processed/ingest_state.json" - --region "$REGION" 2>/dev/null || echo '{}'; }
field() { python3 -c "import json,sys; print(json.load(sys.stdin).get('$1', '$2'))"; }
if [ "$(state | field complete False)" = "True" ] && [ -z "${REINGEST:-}" ]; then
  echo "   이미 적재가 끝나 있어 건너뜁니다. (응답자 $(state | field respondents 0)명)"
else
  # 문항 정의를 먼저 올리고, 응답 파일을 올리면 적재 Lambda가 자동으로 시작한다.
  aws s3 cp data/questions.json "s3://$DOCS/raw/$SURVEY/questions.json" --region "$REGION" --only-show-errors
  aws s3 cp data/responses.csv "s3://$DOCS/raw/$SURVEY/responses.csv" --region "$REGION" --only-show-errors
  echo "   적재를 기다립니다. (보통 3~6분)"
  for i in $(seq 1 60); do
    sleep 15
    S="$(state)"
    DONE="$(echo "$S" | python3 -c "import json,sys; print(len(json.load(sys.stdin).get('done', {})))")"
    echo "   $(date +%H:%M:%S) 응답자 ${DONE}명 적재됨"
    if [ "$(echo "$S" | field complete False)" = "True" ]; then break; fi
    if [ "$i" -ge 10 ] && [ "$DONE" = "0" ]; then
      echo "   2분 넘게 진행이 없습니다. CloudWatch의 적재 Lambda 로그를 확인해 주세요."
      break
    fi
  done
  echo "   적재 결과: $(state | python3 -c "import json,sys; d=json.load(sys.stdin); print(json.dumps(d.get('totals', {}), ensure_ascii=False), '완료' if d.get('complete') else '미완료')")"
fi

echo "--- 질문 한 건"
curl -s -X POST "$SITE/api/ask" -H "Content-Type: application/json" \
  -d '{"question": "30대 직장인 중에 환불이 불편하다고 한 사람이 몇 명이고 뭐라고 했어?"}' | python3 -c "
import json, sys
d = json.load(sys.stdin)
print('  ', d.get('answer') or d)
print('  ', '확인한 조각', d.get('scope', {}).get('checked'), '/', d.get('scope', {}).get('chunks'), '· 걸린 시간(ms)', d.get('timing_ms'))
"

echo
echo "화면 주소: $SITE"
