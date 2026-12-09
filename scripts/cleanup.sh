#!/usr/bin/env bash
# 이 과제로 만든 AWS 자원을 모두 지운다. 되돌릴 수 없다.
# AWS CloudShell(서울 리전)에서 실행:  bash scripts/cleanup.sh
#
# 지우는 것: CloudFormation 스택 jiro-rag 전체
#   (화면·문서·변경 기록 버킷과 그 안의 파일, 벡터 버킷과 인덱스, Lambda 2개와 계층, API, CloudFront,
#    로그 그룹, 대시보드, 경보, 알림 주제, 변경 기록(CloudTrail), 예산)
#   그리고 SAM이 배포용으로 만든 스택 aws-sam-cli-managed-default 와 그 버킷
# 지우지 않는 것: GitHub 저장소, Bedrock 모델 사용 동의(요금 없음), AWS 계정
set -uo pipefail

STACK="jiro-rag"
SAM_STACK="aws-sam-cli-managed-default"
REGION="ap-northeast-2"

if ! aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" >/dev/null 2>&1; then
  echo "스택 $STACK 이 없습니다. 이미 지워졌을 수 있습니다."
else
  echo "지울 자원 (스택 $STACK):"
  aws cloudformation describe-stack-resources --stack-name "$STACK" --region "$REGION" \
    --query "StackResources[].[ResourceType,PhysicalResourceId]" --output text | sed 's/^/   /'
fi
echo
read -r -p "모두 지우려면 delete 라고 입력하세요: " ANSWER
[ "$ANSWER" = "delete" ] || { echo "취소했습니다. 아무것도 지우지 않았습니다."; exit 0; }

physical() {  # 스택 안에서 해당 종류 자원의 실제 이름들
  aws cloudformation describe-stack-resources --stack-name "$1" --region "$REGION" \
    --query "StackResources[?ResourceType=='$2'].PhysicalResourceId" --output text 2>/dev/null
}

empty_bucket() {  # 버전이 켜진 버킷도 비운다
  python3 - "$1" <<'PY'
import sys, boto3
bucket = boto3.resource("s3").Bucket(sys.argv[1])
try:
    bucket.object_versions.delete()
    bucket.objects.all().delete()
    print(f"   비움: {sys.argv[1]}")
except Exception as error:
    print(f"   비우지 못함: {sys.argv[1]} ({type(error).__name__}: {error})")
PY
}

if aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" >/dev/null 2>&1; then
  echo "1/4 변경 기록 멈추기 (지우는 동안 새 기록 파일이 생기지 않도록)"
  for trail in $(physical "$STACK" "AWS::CloudTrail::Trail"); do
    aws cloudtrail stop-logging --name "$trail" --region "$REGION" && echo "   멈춤: $trail"
  done

  echo "2/4 버킷 비우기"
  for bucket in $(physical "$STACK" "AWS::S3::Bucket"); do empty_bucket "$bucket"; done

  echo "3/4 스택 지우기 (CloudFront 때문에 5~15분 걸릴 수 있음)"
  aws cloudformation delete-stack --stack-name "$STACK" --region "$REGION"
  if aws cloudformation wait stack-delete-complete --stack-name "$STACK" --region "$REGION"; then
    echo "   스택 $STACK 삭제 완료"
  else
    echo "   스택 삭제가 끝나지 않았습니다. 지워지지 않은 자원:"
    aws cloudformation describe-stack-events --stack-name "$STACK" --region "$REGION" \
      --query "StackEvents[?ResourceStatus=='DELETE_FAILED'].[LogicalResourceId,ResourceStatusReason]" --output text | sed 's/^/   /'
    echo "   위 내용을 확인한 뒤 이 스크립트를 다시 실행하세요."
    exit 1
  fi
fi

echo "4/4 SAM 배포용 스택과 버킷 지우기"
if aws cloudformation describe-stacks --stack-name "$SAM_STACK" --region "$REGION" >/dev/null 2>&1; then
  for bucket in $(physical "$SAM_STACK" "AWS::S3::Bucket"); do empty_bucket "$bucket"; done
  aws cloudformation delete-stack --stack-name "$SAM_STACK" --region "$REGION"
  aws cloudformation wait stack-delete-complete --stack-name "$SAM_STACK" --region "$REGION" \
    && echo "   스택 $SAM_STACK 삭제 완료" || echo "   스택 $SAM_STACK 삭제가 끝나지 않았습니다."
else
  echo "   없음 (건너뜀)"
fi

echo
echo "== 남은 것 확인"
echo "스택:"
aws cloudformation list-stacks --region "$REGION" --stack-status-filter CREATE_COMPLETE UPDATE_COMPLETE DELETE_FAILED ROLLBACK_COMPLETE UPDATE_ROLLBACK_COMPLETE \
  --query "StackSummaries[].[StackName,StackStatus]" --output text | sed 's/^/   /'
echo "이름에 jiro-rag 또는 aws-sam-cli 가 들어간 버킷:"
aws s3api list-buckets --query "Buckets[?contains(Name,'jiro-rag') || contains(Name,'aws-sam-cli')].Name" --output text | sed 's/^/   /'
echo "벡터 버킷:"
aws s3vectors list-vector-buckets --region "$REGION" --query "vectorBuckets[].vectorBucketName" --output text 2>/dev/null | sed 's/^/   /'
echo "이름에 jiro-rag 가 들어간 로그 그룹:"
aws logs describe-log-groups --region "$REGION" --query "logGroups[?contains(logGroupName,'jiro-rag')].logGroupName" --output text | sed 's/^/   /'
echo "Lambda 함수:"
aws lambda list-functions --region "$REGION" --query "Functions[?contains(FunctionName,'jiro-rag')].FunctionName" --output text | sed 's/^/   /'
echo
echo "위 항목 아래에 아무것도 나오지 않으면 모두 지워진 것입니다."
