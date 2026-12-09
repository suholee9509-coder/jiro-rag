"""CloudWatch에 쌓인 지표와 로그를 숫자로 뽑아 본다 (4주차 운영 결과 정리용).

  python3 scripts/ops_summary.py            # 최근 3시간
  python3 scripts/ops_summary.py 24         # 최근 24시간

AWS CloudShell에서 실행한다. 화면(대시보드)에서 보는 것과 같은 값을 글자로 찍어 준다.
"""

import datetime
import sys
import time

import boto3

STACK, REGION = "jiro-rag", "ap-northeast-2"
hours = float(sys.argv[1]) if len(sys.argv) > 1 else 3
end = datetime.datetime.now(datetime.timezone.utc)
start = end - datetime.timedelta(hours=hours)

outputs = {o["OutputKey"]: o["OutputValue"] for o in
           boto3.client("cloudformation", region_name=REGION).describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]}
function, log_group = outputs["QueryFunctionName"], outputs["QueryLogGroupName"]
cloudwatch = boto3.client("cloudwatch", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)
period = max(60, int(hours * 3600))
period -= period % 60


def metric(namespace, name, dimensions, stat):
    key = "ExtendedStatistics" if stat.startswith("p") else "Statistics"
    points = cloudwatch.get_metric_statistics(
        Namespace=namespace, MetricName=name, Dimensions=[{"Name": k, "Value": v} for k, v in dimensions.items()],
        StartTime=start, EndTime=end, Period=period, **{key: [stat]}).get("Datapoints", [])
    if not points:
        return None
    values = [(p.get("ExtendedStatistics") or {}).get(stat, p.get(stat)) for p in points]
    return sum(values) if stat == "Sum" else max(values)


def insights(query):
    query_id = logs.start_query(logGroupName=log_group, startTime=int(start.timestamp()),
                                endTime=int(end.timestamp()), queryString=query)["queryId"]
    for _ in range(60):
        result = logs.get_query_results(queryId=query_id)
        if result["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
        time.sleep(1)
    rows = [{f["field"]: f["value"] for f in row if not f["field"].startswith("@ptr")} for row in result.get("results", [])]
    return result["status"], rows


def show(title, query):
    status, rows = insights(query)
    print(f"\n[{title}]")
    if status != "Complete":
        print(f"   조회 상태: {status}")
    if not rows:
        print("   (해당 로그 없음)")
        return
    for row in rows:
        print("   " + " | ".join(f"{k}={v}" for k, v in row.items()))


def fmt(value, unit=""):
    return "기록 없음" if value is None else f"{value:,.0f}{unit}"


print(f"기간: 최근 {hours:g}시간 ({start:%m-%d %H:%M} ~ {end:%m-%d %H:%M} UTC)")
print(f"대시보드: {outputs.get('DashboardUrl', '')}")

api = {"ApiName": STACK, "Stage": "prod"}
print("\n[API Gateway]")
print(f"   요청 수 {fmt(metric('AWS/ApiGateway', 'Count', api, 'Sum'), '건')}, "
      f"4XX {fmt(metric('AWS/ApiGateway', '4XXError', api, 'Sum'), '건')}, "
      f"5XX {fmt(metric('AWS/ApiGateway', '5XXError', api, 'Sum'), '건')}")
print(f"   응답 시간 p50 {fmt(metric('AWS/ApiGateway', 'Latency', api, 'p50'), 'ms')}, "
      f"p90 {fmt(metric('AWS/ApiGateway', 'Latency', api, 'p90'), 'ms')}, "
      f"최대 {fmt(metric('AWS/ApiGateway', 'Latency', api, 'Maximum'), 'ms')}")

fn = {"FunctionName": function}
print("\n[질문 처리 Lambda]")
print(f"   실행 {fmt(metric('AWS/Lambda', 'Invocations', fn, 'Sum'), '회')}, "
      f"오류 {fmt(metric('AWS/Lambda', 'Errors', fn, 'Sum'), '회')}, "
      f"제한 걸림 {fmt(metric('AWS/Lambda', 'Throttles', fn, 'Sum'), '회')}, "
      f"동시 실행 최대 {fmt(metric('AWS/Lambda', 'ConcurrentExecutions', fn, 'Maximum'), '개')}")
print(f"   실행 시간 p50 {fmt(metric('AWS/Lambda', 'Duration', fn, 'p50'), 'ms')}, "
      f"p90 {fmt(metric('AWS/Lambda', 'Duration', fn, 'p90'), 'ms')}, "
      f"최대 {fmt(metric('AWS/Lambda', 'Duration', fn, 'Maximum'), 'ms')}")

alarms = cloudwatch.describe_alarms(AlarmNamePrefix=STACK).get("MetricAlarms", [])
print("\n[경보 상태]")
for alarm in alarms:
    print(f"   {alarm['AlarmDescription']}: {alarm['StateValue']} (바뀐 시각 {alarm['StateUpdatedTimestamp']:%m-%d %H:%M} UTC)")

show("경로·응답 코드별 요청",
     "filter event = 'request' | stats count() as requests, avg(ms) as avg_ms, max(ms) as max_ms by path, status | sort requests desc")
show("질문 결과·멈춘 이유별",
     "filter event = 'ask' | stats count() as questions, avg(total_ms) as avg_ms, max(total_ms) as max_ms, avg(checked) as avg_checked by kind, stop_reason | sort questions desc")
show("단계별 평균 시간 (답변이 나온 질문)",
     "filter event = 'ask' and kind = 'answer' | stats count() as questions, avg(ms.interpret) as interpret, avg(ms.embed) as embed, avg(ms.search_confirm) as search_confirm, avg(ms.answer) as answer, pct(total_ms, 50) as p50_total, pct(total_ms, 90) as p90_total, max(total_ms) as max_total")
# 토큰 수는 로그 줄에서 직접 읽는다 (자동으로 뽑힌 항목에는 잡히지 않았다).
TOKENS = 'parse @message /"tokens_in": (?<tin>\\d+), "tokens_out": (?<tout>\\d+)/'
show("모델 토큰과 확인한 조각",
     f"filter event = 'ask' | {TOKENS} | stats count() as questions, sum(tin) as tokens_in, sum(tout) as tokens_out, "
     "sum(checked) as chunks_checked, avg(tin) as avg_tokens_in, max(tin) as max_tokens_in")
show("결과 종류별 토큰",
     f"filter event = 'ask' | {TOKENS} | stats count() as questions, avg(tin) as avg_tokens_in, avg(tout) as avg_tokens_out, "
     "max(tin) as max_tokens_in by kind")
show("가장 느렸던 질문 5건",
     "filter event = 'ask' | fields total_ms, checked, stop_reason, question | sort total_ms desc | limit 5")
show("답변을 다시 쓴 경우 (숫자 대조에서 걸림)",
     "filter event = 'ask' and kind = 'answer' | stats count() as answers, sum(answer_attempts) as attempts, sum(answer_fallback) as fallbacks")
show("질문 해석 보정",
     "filter event = 'condition_dropped' or event = 'interpret_empty' | stats count() as times by event")
show("해석을 한 번 더 물은 질문 (모델이 찾을 내용을 비워서 돌려줌)",
     "filter event = 'interpret_empty' | stats count() as times by question | sort times desc | limit 20")
show("지워진 조건 (모델이 짐작해 넣은 만족도 조건)",
     "filter event = 'condition_dropped' | fields question, field | limit 20")
show("질문별 해석과 확인 범위 (같은 질문이 매번 같은지)",
     "filter event = 'ask' and kind = 'answer' and scope_chunks > 3000 | fields question, topic, checked, respondents, stop_reason, total_ms | sort question asc | limit 40")
show("오류 로그",
     "filter event = 'error' or @message like /Task timed out/ or @message like /Traceback/ | fields @timestamp, path, error, message | sort @timestamp desc | limit 20")
show("Lambda 실행 보고 (메모리, 처음 켜질 때 걸린 시간)",
     "filter @type = 'REPORT' | stats count() as runs, max(@maxMemoryUsed / 1000000) as max_memory_mb, avg(@duration) as avg_ms, max(@duration) as max_ms, count(@initDuration) as cold_starts, avg(@initDuration) as avg_cold_start_ms")
