# Jiro(가칭) 설문 응답 챗봇

설문 주관식 응답에 평소 말투로 질문하면, 해당하는 응답을 찾아 인원수와 원문을 출처와 함께 답하는 RAG 챗봇입니다. 리서치 인텔리전스 플랫폼 Jiro(가칭)의 기능 중 하나이며, <클라우드 아키텍처> 수업 과제로 진행합니다.

## 진행 상황

| 주차 | 내용 | 상태 |
|---|---|---|
| 1주차 | 서비스 기획 및 AWS 아키텍처 설계 | 완료 |
| 2주차 | AWS 환경 및 개발 환경 구성, 연결 확인 API 배포 | 완료 |
| 3주차 | RAG 챗봇 MVP 구현 (데이터 적재, 질문 답변, 웹 화면) | 이 저장소 |

## 할 수 있는 것

| 기능 | 예 |
|---|---|
| 질문하고 답 받기 | "배송이 느리다고 한 사람이 얼마나 돼?" → 인원수와 대표 원문 |
| 조건으로 좁혀 묻기 | "30대 직장인 중에 환불이 불편하다고 한 사람은?" |
| 이어서 묻기 | "그중 여성은?" |
| 출처 확인 | 답변의 출처 번호를 누르면 원문, 문항, 응답자 범주가 보임 |
| 근거가 없으면 안내 | "경쟁사 가격은 얼마야?" → 찾지 못했다고 안내 (지어내지 않음) |

## 구성

```
브라우저 → CloudFront ─┬→ S3 웹 버킷 (화면 파일)
                       └→ API Gateway → Lambda(질문 처리) ─┬→ S3 문서 버킷 (응답자 표 파일)
                                                          ├→ S3 Vectors (응답 조각 벡터)
                                                          └→ Bedrock (Titan 임베딩, Claude Haiku 5.5)

설문 파일 → S3 문서 버킷 raw/ → Lambda(적재) → Bedrock(분할·임베딩) → S3 Vectors
```

### 질문에 답하는 순서

1. **질문 해석**: 생성 모델이 질문을 대상(누구), 내용(무엇), 문항으로 나눕니다.
2. **질문 임베딩**: 내용 부분을 벡터로 바꿉니다.
3. **후보 찾기**: 대상을 검색 조건으로 걸어, 뜻이 가까운 순서로 응답 조각을 받습니다.
4. **후보 확인**: 50개씩 묶어 여러 묶음을 동시에 생성 모델에 보내 해당하는 조각을 가려냅니다. 뒤쪽 묶음에서 더 나오지 않으면 멈춥니다.
5. **인원수 계산**: 코드가 응답자 번호를 중복 없이 셉니다. 생성 모델은 세지 않습니다.
6. **답변 생성**: 생성 모델이 그 숫자와 대표 원문으로 문장을 쓰고, 코드가 문장 속 숫자를 다시 대조합니다.

### 데이터를 넣는 순서

문서 버킷의 `raw/` 폴더에 응답 CSV가 올라오면 적재 Lambda가 자동으로 시작합니다.
내용 없는 답을 빼고 → 한 답에 내용이 둘이면 조각 둘로 나누고 → "문항 내용 + 조각 글"로 임베딩해 → 응답자 번호·문항·프로필·객관식 답과 함께 벡터 인덱스에 넣습니다. 이미 넣은 응답자는 건너뜁니다.

| AWS 서비스 | 쓰는 곳 |
|---|---|
| Amazon S3 | 화면 파일 버킷, 설문 문서 버킷 (둘 다 비공개) |
| Amazon CloudFront | 화면과 API를 한 주소로 전달. 웹 버킷은 CloudFront만 읽음(OAC) |
| Amazon API Gateway (REST API) | 질문을 받는 창구. 초당 5회 호출 제한 |
| AWS Lambda (Python 3.13) | 질문 처리 함수, 적재 함수 |
| Amazon S3 Vectors | 벡터 인덱스 `responses` (1,024차원, 코사인 거리, ENHANCED) |
| Amazon Bedrock | Titan Text Embeddings V2, Claude Haiku 5.5 |
| AWS IAM | 함수마다 필요한 권한만 부여 |
| Amazon CloudWatch | 로그(30일 보관), 오류·지연 경보 |
| AWS CloudTrail | 문서 버킷의 파일 변경 기록 |
| AWS Budgets | 월 예산 알림 (선택) |

리전은 서울(ap-northeast-2)입니다. Claude Haiku 5.5는 서울 리전에서 글로벌 추론 프로필로 호출합니다.

## 폴더

```
template.yaml         AWS 자원 전체를 정의한 설정 파일 (AWS SAM)
deploy.sh, setup.sh   배포 → 화면·데이터 올리기 → 적재 대기 → 동작 확인
src/common.py         두 Lambda가 함께 쓰는 기능 (임베딩, 생성 모델 호출, 로그)
src/ingest/app.py     적재 Lambda
src/query/app.py      질문 처리 Lambda
web/                  화면 (index.html, app.js, app.css, craft.css)
data/                 가상 설문 데이터 (문항 정의, 응답, 평가용 정답)
scripts/make_data.py  가상 설문 데이터를 만드는 스크립트
scripts/evaluate.py   배포된 챗봇이 정답을 얼마나 찾는지 재는 스크립트
scripts/dev_server.py AWS 없이 화면을 확인하는 개발용 서버
tests/                AWS 없이 적재와 질문 흐름을 확인하는 테스트
```

## 가상 데이터

`data/`의 설문은 수업 과제용으로 지어낸 것입니다(온라인 쇼핑몰 만족도 설문, 응답자 1,000명, 객관식 15문항 + 주관식 5문항). 실제 응답이나 개인정보는 없습니다. 돌려 말한 답, 짧은 답, 오타, 내용 없는 답을 섞었습니다.

## 배포

AWS 콘솔의 CloudShell에서 실행하면 따로 설치할 것이 없습니다. 콘솔 오른쪽 위에서 리전을 **서울**로 바꾼 뒤 CloudShell을 엽니다.

```bash
bash setup.sh                 # 알림 없이
bash setup.sh me@example.com  # 예산·오류 알림을 메일로 받기
```

저장소를 내려받고, AWS 자원을 만들거나 갱신하고, 화면과 가상 설문 데이터를 올린 뒤, 적재가 끝나면 연결 확인과 질문 한 건을 실행해 결과를 보여줍니다. 처음 적재는 3~6분 걸립니다.

생성 모델을 바꾸려면 폴더 안에서 `MODEL=<추론 프로필 ID> ./deploy.sh`를 실행합니다.

### 처음 한 번 필요한 것

Anthropic 모델을 계정에서 처음 쓸 때는 사용 목적 제출과 모델 약관 동의가 필요합니다. 연결 확인에서 "생성 모델 호출"만 실패하면 Bedrock 콘솔의 모델 카탈로그에서 해당 모델을 열어 안내에 따릅니다.

## 주소

| 경로 | 내용 |
|---|---|
| `/` | 분석 화면 |
| `POST /api/ask` | 질문에 답하기. `{"question": "...", "history": [...]}` |
| `GET /api/survey` | 설문 정보 |
| `GET /api/health` | 연결 확인 |

## 테스트

```bash
pip install boto3
python3 -m unittest discover tests     # 적재와 질문 흐름 (AWS 없이)
python3 scripts/dev_server.py          # 화면 확인용 서버 (http://localhost:8765)
```

## 지우기

```bash
aws s3 rm "s3://$(aws cloudformation describe-stacks --stack-name jiro-rag --region ap-northeast-2 --query "Stacks[0].Outputs[?OutputKey=='WebBucketName'].OutputValue" --output text)" --recursive
sam delete --stack-name jiro-rag --region ap-northeast-2
```

문서 버킷과 변경 기록 버킷에는 파일이 들어 있으므로 지우기 전에 비워야 합니다(콘솔의 "비우기"가 가장 간단합니다).
