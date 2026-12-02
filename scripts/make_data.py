"""가상 설문 데이터를 만든다. (온라인 쇼핑몰 만족도 설문, 응답자 1,000명)

실제 응답이 아니라 과제용으로 지어낸 데이터다.
같은 시드로 실행하면 항상 같은 파일이 나온다.

  python3 scripts/make_data.py

만드는 파일
  data/questions.json   설문 문항 정의
  data/responses.csv    응답자 프로필 + 객관식 15문항 + 주관식 5문항
  data/labels.json      주관식 답마다 어떤 주제를 담았는지 (평가용 정답)
"""

import csv
import json
import os
import random

SEED = 20261202
N = 1000
OUT = os.path.join(os.path.dirname(__file__), "..", "data")

SCALE5 = ["매우 불만족", "불만족", "보통", "만족", "매우 만족"]

PROFILE = [
    {"id": "age_group", "text": "나이대", "options": ["20대", "30대", "40대", "50대 이상"]},
    {"id": "gender", "text": "성별", "options": ["여성", "남성"]},
    {"id": "job", "text": "직업군", "options": ["직장인", "학생", "자영업", "주부", "기타"]},
    {"id": "usage_period", "text": "이용 기간", "options": ["6개월 미만", "6개월~1년", "1~3년", "3년 이상"]},
]

QUESTIONS = [
    {"id": "q1", "no": 1, "type": "objective", "short": "전반 만족도", "text": "쇼핑몰에 전반적으로 얼마나 만족하시나요?", "options": SCALE5},
    {"id": "q2", "no": 2, "type": "objective", "short": "배송 만족도", "text": "배송 속도에 얼마나 만족하시나요?", "options": SCALE5},
    {"id": "q3", "no": 3, "type": "objective", "short": "품질 만족도", "text": "상품 품질에 얼마나 만족하시나요?", "options": SCALE5},
    {"id": "q4", "no": 4, "type": "objective", "short": "가격 만족도", "text": "가격에 얼마나 만족하시나요?", "options": SCALE5},
    {"id": "q5", "no": 5, "type": "objective", "short": "고객센터 만족도", "text": "고객센터 응대에 얼마나 만족하시나요?", "options": SCALE5},
    {"id": "q6", "no": 6, "type": "objective", "short": "앱 편의성 만족도", "text": "앱·웹 사용 편의성에 얼마나 만족하시나요?", "options": SCALE5},
    {"id": "q7", "no": 7, "type": "objective", "short": "반품·환불 경험", "text": "최근 6개월 안에 반품이나 환불을 해 본 적이 있나요?", "options": ["있음", "없음"]},
    {"id": "q8", "no": 8, "type": "objective", "short": "반품·환불 절차 만족도", "text": "반품·환불 절차에 얼마나 만족하시나요?", "options": SCALE5 + ["해당 없음"]},
    {"id": "q9", "no": 9, "type": "objective", "short": "이용 빈도", "text": "쇼핑몰을 얼마나 자주 이용하시나요?", "options": ["주 1회 이상", "월 2~3회", "월 1회", "그보다 적음"]},
    {"id": "q10", "no": 10, "type": "objective", "short": "주 구매 품목", "text": "주로 구매하는 품목은 무엇인가요?", "options": ["식품", "패션", "생활용품", "가전·디지털", "뷰티"]},
    {"id": "q11", "no": 11, "type": "objective", "short": "주 이용 기기", "text": "주로 어떤 기기로 이용하시나요?", "options": ["모바일 앱", "모바일 웹", "PC"]},
    {"id": "q12", "no": 12, "type": "objective", "short": "멤버십", "text": "유료 멤버십에 가입하셨나요?", "options": ["가입", "미가입"]},
    {"id": "q13", "no": 13, "type": "objective", "short": "월 구매 금액", "text": "한 달 평균 구매 금액은 어느 정도인가요?", "options": ["5만원 미만", "5~10만원", "10~30만원", "30만원 이상"]},
    {"id": "q14", "no": 14, "type": "objective", "short": "재이용 의향", "text": "앞으로도 계속 이용할 의향이 있나요?", "options": ["전혀 없음", "없음", "보통", "있음", "매우 있음"]},
    {"id": "q15", "no": 15, "type": "objective", "short": "추천 의향", "text": "주변에 추천할 의향이 있나요?", "options": ["전혀 없음", "없음", "보통", "있음", "매우 있음"]},
    {"id": "q16", "no": 16, "type": "subjective", "short": "만족스러웠던 점", "text": "쇼핑몰을 이용하면서 가장 만족스러웠던 점은 무엇인가요?"},
    {"id": "q17", "no": 17, "type": "subjective", "short": "불편했던 점", "text": "이용하면서 불편했던 점이 있다면 적어 주세요."},
    {"id": "q18", "no": 18, "type": "subjective", "short": "개선되었으면 하는 점", "text": "개선되었으면 하는 점은 무엇인가요?"},
    {"id": "q19", "no": 19, "type": "subjective", "short": "다른 쇼핑몰과 다른 점", "text": "다른 쇼핑몰과 비교했을 때 어떤 점이 다르다고 느끼셨나요?"},
    {"id": "q20", "no": 20, "type": "subjective", "short": "그 밖에 하고 싶은 말", "text": "그 밖에 하고 싶은 말이 있다면 자유롭게 적어 주세요."},
]

TOPIC_NAMES = {
    "delivery_late": "배송 지연",
    "packaging_bad": "포장 불량",
    "refund_hard": "환불·반품 불편",
    "cs_bad": "고객센터 불만",
    "price_high": "가격이 비쌈",
    "app_bug": "앱 오류·느림",
    "quality_bad": "상품 품질 불만",
    "search_hard": "상품 찾기 불편",
    "coupon_bad": "쿠폰·혜택 불만",
    "stock_out": "품절·재고 부족",
    "delivery_fast": "배송이 빠름",
    "price_low": "가격이 저렴함",
    "variety": "상품이 다양함",
    "app_easy": "앱이 편리함",
    "cs_kind": "고객센터가 친절함",
    "quality_good": "상품 품질이 좋음",
    "coupon_good": "쿠폰·혜택이 좋음",
}
NEG = ["delivery_late", "packaging_bad", "refund_hard", "cs_bad", "price_high",
       "app_bug", "quality_bad", "search_hard", "coupon_bad", "stock_out"]
POS = ["delivery_fast", "price_low", "variety", "app_easy", "cs_kind", "quality_good", "coupon_good"]
# 같이 나올 수 없는 짝
OPPOSITE = {"delivery_late": "delivery_fast", "price_high": "price_low", "app_bug": "app_easy",
            "cs_bad": "cs_kind", "quality_bad": "quality_good", "coupon_bad": "coupon_good"}

DAYS = ["사흘", "4일", "5일", "일주일", "일주일 넘게", "열흘", "2주", "2주 넘게"]
ITEMS = {"식품": ["과일", "냉동식품", "반찬", "생수", "계란"], "패션": ["니트", "청바지", "원피스", "운동화", "패딩"],
         "생활용품": ["세제", "휴지", "수건", "그릇", "수납함"], "가전·디지털": ["이어폰", "충전기", "청소기", "모니터", "키보드"],
         "뷰티": ["선크림", "샴푸", "립스틱", "마스크팩", "향수"]}

# 주제마다: direct(주제 단어가 드러난 답), indirect(돌려 말한 답), short(짧은 답),
#           wish(개선 요청), compare(다른 쇼핑몰과 비교)
BANK = {
    "delivery_late": {
        "direct": ["배송이 너무 느려요", "배송이 생각보다 오래 걸렸어요", "주문하고 {days} 걸려서 받았어요", "배송이 예정일보다 늦게 왔습니다",
                   "배송 지연이 잦아요", "배송이 늦어서 필요한 날에 못 썼어요", "{item} 시켰는데 배송만 {days} 걸렸어요",
                   "출고가 늦어서 배송이 계속 밀렸어요", "배송 예정일이 두 번이나 바뀌었어요", "주말 끼면 배송이 한참 늦어져요"],
        "indirect": ["주문한 걸 잊어버릴 때쯤 도착했어요", "받기까지 {days} 기다렸습니다", "언제 오나 계속 조회만 했네요",
                     "급하게 필요해서 시켰는데 결국 동네 마트에서 다시 샀어요", "도착 예정이라더니 그날 안 오더라고요",
                     "택배 기다리다 지쳤어요", "선물하려고 샀는데 날짜를 못 맞췄어요", "결제는 바로 되는데 물건은 한참 뒤에 와요"],
        "short": ["배송 느림", "배송이 늦음", "넘 늦게 옴", "배송 지연", "늦게 와요"],
        "wish": ["배송을 좀 더 빨리 해 주세요", "배송 기간을 줄여 주셨으면 합니다", "도착 예정일을 지켜 주세요", "당일 출고를 늘려 주세요",
                 "배송이 늦어지면 미리 알려 주세요", "주말에도 배송해 주면 좋겠어요"],
        "compare": ["다른 곳은 다음 날 오는데 여기는 며칠씩 걸려요", "다른 쇼핑몰보다 배송이 확실히 느려요", "배송만큼은 다른 데가 더 빠릅니다"],
    },
    "packaging_bad": {
        "direct": ["포장이 엉망이었어요", "포장이 너무 허술해요", "박스가 찌그러져서 왔어요", "포장이 뜯어진 채로 도착했어요",
                   "완충재가 없어서 {item}이(가) 깨져 있었어요", "포장 상태가 안 좋았습니다", "과대 포장이 심해요",
                   "포장이 부실해서 내용물이 샜어요", "테이프도 제대로 안 붙어 있었어요"],
        "indirect": ["상자를 열어 보니 안에서 다 굴러다니고 있었어요", "뽁뽁이 하나 없이 그냥 넣어서 보냈더라고요",
                     "받자마자 박스가 젖어 있어서 놀랐어요", "작은 물건 하나에 큰 상자가 와서 쓰레기만 늘어요",
                     "내용물이 터져서 다른 물건에 다 묻었어요", "비닐 한 겹에 그냥 담겨 왔습니다", "상자 모서리가 다 터져서 왔어요"],
        "short": ["포장 별로", "포장 부실", "박스 찌그러짐", "과대포장", "포장이 아쉬움"],
        "wish": ["포장을 좀 더 꼼꼼히 해 주세요", "깨지는 물건은 완충재를 넣어 주세요", "과대 포장을 줄여 주세요", "포장에 신경 써 주셨으면 해요",
                 "친환경 포장으로 바꿔 주세요"],
        "compare": ["다른 데는 포장이 꼼꼼한데 여기는 대충이에요", "포장은 다른 쇼핑몰이 훨씬 낫습니다"],
    },
    "refund_hard": {
        "direct": ["환불이 너무 오래 걸려요", "환불 절차가 복잡해요", "반품 신청이 번거로웠어요", "환불 신청하고 {days} 기다렸어요",
                   "반품 접수하는 메뉴를 찾기 어려웠어요", "환불이 불편합니다", "반품 배송비가 부담돼요",
                   "교환·환불 과정이 너무 까다로워요", "반품하려면 단계가 너무 많아요", "환불 처리 상태를 알 수가 없어요"],
        "indirect": ["돈 돌려받기까지 한참 걸렸어요", "물건은 보냈는데 입금이 안 돼서 몇 번을 문의했어요",
                     "어디서 취소하는지 한참 찾았음", "마음에 안 들어서 돌려보내려다 그냥 포기했어요",
                     "보낸 지 {days} 됐는데 카드 취소가 아직이에요", "되돌려 보내는 택배비를 제가 내야 해서 그냥 썼어요",
                     "사이즈가 안 맞았는데 바꾸는 과정이 너무 힘들었어요", "결제 취소 버튼이 왜 그렇게 숨어 있는지 모르겠어요"],
        "short": ["환불 느림", "환불 불편", "반품 어려움", "반품이 번거로움", "환불 오래 걸림"],
        "wish": ["환불을 빨리 처리해 주세요", "반품 절차를 간단하게 해 주세요", "반품 신청 버튼을 찾기 쉽게 해 주세요", "무료 반품이 됐으면 좋겠어요",
                 "환불 진행 상황을 알려 주세요", "교환을 쉽게 할 수 있게 해 주세요"],
        "compare": ["다른 곳은 환불이 바로 되는데 여기는 한참 걸려요", "반품은 다른 쇼핑몰이 훨씬 편해요", "여기는 환불받기가 유독 어렵습니다"],
    },
    "cs_bad": {
        "direct": ["고객센터 연결이 너무 안 돼요", "상담원이 불친절했어요", "고객센터 답변이 늦어요", "문의를 남겨도 답이 없어요",
                   "고객센터 통화 대기가 너무 길어요", "상담원마다 말이 달라요", "챗봇만 나오고 사람이랑 연결이 안 돼요",
                   "문의 답변이 성의가 없어요", "고객센터 대응이 실망스러웠습니다"],
        "indirect": ["전화를 세 번 걸어도 받지를 않아요", "물어본 것과 상관없는 복사한 답만 왔어요", "문의 남기고 {days} 뒤에야 답이 왔어요",
                     "같은 내용을 사람 바뀔 때마다 다시 설명해야 했어요", "자동 응답만 계속 돌아서 답답했어요",
                     "상담 시간이 너무 짧아서 퇴근하고는 물어볼 수가 없어요", "해결해 준다더니 연락이 없었어요"],
        "short": ["상담 연결 안 됨", "고객센터 불친절", "답변 느림", "문의 답이 없음", "상담 별로"],
        "wish": ["고객센터 연결이 잘 됐으면 좋겠어요", "문의 답변을 빨리 해 주세요", "상담 시간을 늘려 주세요", "상담원 연결을 쉽게 해 주세요",
                 "채팅 상담을 늘려 주세요"],
        "compare": ["다른 곳은 문의하면 바로 답이 오는데 여기는 며칠 걸려요", "고객 응대는 다른 쇼핑몰이 더 낫습니다"],
    },
    "price_high": {
        "direct": ["가격이 비싼 편이에요", "다른 곳보다 가격이 높아요", "배송비가 비싸요", "가격이 자꾸 올라요", "{item} 가격이 너무 비쌉니다",
                   "가격 대비 별로예요", "무료 배송 기준 금액이 너무 높아요", "할인한다고 해도 원래 가격이 비싸요"],
        "indirect": ["같은 물건이 다른 데서는 몇 천 원 더 싸더라고요", "장바구니에 담아 놓고 결제하기가 망설여져요",
                     "지난달보다 또 올라서 놀랐어요", "택배비까지 내면 동네에서 사는 게 나아요", "지갑 사정에는 부담스러운 편입니다",
                     "세일할 때 아니면 손이 잘 안 가요", "조금만 사도 금방 5만원이 넘어요"],
        "short": ["비쌈", "가격이 비쌈", "배송비 비쌈", "너무 비싸요", "가격 부담"],
        "wish": ["가격을 좀 낮춰 주세요", "배송비를 내려 주세요", "무료 배송 기준을 낮춰 주세요", "가격이 더 저렴했으면 좋겠어요", "할인을 더 자주 해 주세요"],
        "compare": ["다른 쇼핑몰보다 조금씩 더 비싸요", "가격은 다른 곳이 더 쌉니다", "같은 상품인데 여기가 제일 비쌌어요"],
    },
    "app_bug": {
        "direct": ["앱이 자주 멈춰요", "앱이 너무 느려요", "결제할 때 오류가 나요", "앱이 자꾸 꺼져요", "로그인이 자꾸 풀려요",
                   "업데이트하고 나서 앱이 버벅거려요", "장바구니가 가끔 비워져요", "결제 화면에서 오류가 자주 납니다", "앱 로딩이 너무 오래 걸려요"],
        "indirect": ["결제 버튼을 눌렀는데 화면이 하얗게 되고 끝이에요", "한 번 켜면 한참 빙글빙글 돌아요", "담아 둔 물건이 다음 날 보니 사라져 있었어요",
                     "쓰다가 튕겨서 처음부터 다시 했어요", "비밀번호를 매번 다시 넣으라고 해요", "사진이 안 떠서 뭘 사는지 모르겠어요",
                     "돈은 빠져나갔는데 주문 내역에는 없어서 식겁했어요"],
        "short": ["앱 느림", "앱 오류", "자꾸 튕김", "결제 오류", "앱이 버벅임"],
        "wish": ["앱 오류를 고쳐 주세요", "앱 속도를 개선해 주세요", "결제 오류가 없었으면 좋겠어요", "앱이 안 꺼지게 해 주세요", "로그인이 유지되게 해 주세요"],
        "compare": ["다른 쇼핑몰 앱은 빠른데 여기는 너무 느려요", "앱 완성도는 다른 곳이 훨씬 높아요"],
    },
    "quality_bad": {
        "direct": ["상품 품질이 기대 이하였어요", "사진이랑 실물이 달라요", "{item} 품질이 별로였어요", "불량품이 왔어요", "금방 망가졌어요",
                   "품질이 가격만큼 안 돼요", "상세 설명이랑 다른 물건이 왔어요", "마감이 엉성해요", "신선하지 않은 상품이 왔어요"],
        "indirect": ["받아 보니 화면에서 본 색이 아니었어요", "두 번 쓰고 고장 났습니다", "한 번 빨았더니 다 늘어났어요", "실밥이 다 풀려 있었어요",
                     "유통기한이 며칠 안 남은 게 왔어요", "후기 사진이랑 너무 달라서 당황했어요", "채소가 시들어서 왔어요",
                     "싼 게 비지떡이라는 말이 생각났어요"],
        "short": ["품질 별로", "불량", "사진과 다름", "품질이 아쉬움", "금방 고장"],
        "wish": ["품질 관리를 해 주세요", "상세 사진을 실물과 같게 올려 주세요", "불량품 검수를 꼼꼼히 해 주세요", "품질 좋은 상품을 늘려 주세요",
                 "신선식품 관리를 철저히 해 주세요"],
        "compare": ["다른 곳에서 산 것보다 품질이 떨어져요", "품질은 다른 쇼핑몰이 더 믿을 만해요"],
    },
    "search_hard": {
        "direct": ["검색이 잘 안 돼요", "원하는 상품을 찾기 어려워요", "검색 결과가 엉뚱해요", "카테고리 분류가 복잡해요", "필터 기능이 부족해요",
                   "검색하면 광고 상품만 먼저 나와요", "상품 찾는 데 시간이 많이 걸려요", "검색 정확도가 떨어져요"],
        "indirect": ["{item}를(을) 쳤는데 전혀 상관없는 물건만 나와요", "어디에 뭐가 있는지 메뉴를 한참 뒤져야 해요",
                     "사이즈나 색으로 골라 볼 수가 없어요", "원하는 걸 찾다가 그냥 다른 사이트로 갔어요", "위에 뜨는 건 전부 광고더라고요",
                     "띄어쓰기만 달라도 안 나와요", "예전에 샀던 물건을 다시 찾기가 힘들어요"],
        "short": ["검색 불편", "검색이 이상함", "찾기 어려움", "필터 부족", "검색 별로"],
        "wish": ["검색 기능을 개선해 주세요", "필터를 더 다양하게 해 주세요", "카테고리를 보기 쉽게 정리해 주세요", "광고 상품을 줄여 주세요",
                 "검색 결과를 정확하게 해 주세요"],
        "compare": ["다른 쇼핑몰은 검색하면 바로 나오는데 여기는 한참 찾아야 해요", "상품 찾기는 다른 곳이 더 편합니다"],
    },
    "coupon_bad": {
        "direct": ["쿠폰 쓰기가 너무 어려워요", "쿠폰 조건이 까다로워요", "적립금이 너무 적어요", "쿠폰이 막상 결제할 때는 안 돼요",
                   "혜택이 점점 줄어들어요", "멤버십 혜택이 별로 없어요", "쿠폰 유효 기간이 너무 짧아요", "할인 쿠폰이 신규 회원에게만 나와요"],
        "indirect": ["준다고 해서 받았는데 쓸 수 있는 상품이 거의 없어요", "얼마 이상 사야 한다는 조건이 붙어서 결국 못 썼어요",
                     "포인트가 쌓여도 티가 안 나요", "오래 쓴 사람한테는 아무것도 안 주네요", "쓰려고 보니 어제 날짜로 끝났더라고요",
                     "돈 내고 가입했는데 달라진 게 없어요", "이벤트 당첨됐다더니 받은 게 없어요"],
        "short": ["쿠폰 못 씀", "혜택 적음", "적립금 적음", "쿠폰 조건 까다로움", "혜택이 줄었음"],
        "wish": ["쿠폰을 쓰기 쉽게 해 주세요", "기존 회원에게도 혜택을 주세요", "적립금을 늘려 주세요", "쿠폰 사용 조건을 낮춰 주세요", "멤버십 혜택을 늘려 주세요"],
        "compare": ["다른 곳은 쿠폰을 자주 주는데 여기는 거의 없어요", "혜택은 다른 쇼핑몰이 더 좋아요"],
    },
    "stock_out": {
        "direct": ["품절이 너무 잦아요", "사려고 하면 항상 품절이에요", "재고가 없는 상품이 많아요", "{item} 사려는데 계속 품절이에요",
                   "주문했는데 품절이라고 취소됐어요", "인기 상품은 재입고가 너무 늦어요", "원하는 사이즈가 늘 없어요"],
        "indirect": ["결제까지 했는데 며칠 뒤에 물건이 없다고 연락이 왔어요", "들어올 때마다 다 팔렸다고만 나와요",
                     "재입고 알림을 걸어 놨는데 소식이 없어요", "제가 찾는 색은 매번 없더라고요", "장바구니에 넣어 둔 게 어느새 살 수 없게 돼 있어요",
                     "언제 다시 들어오는지 알 길이 없어요"],
        "short": ["품절 잦음", "재고 없음", "맨날 품절", "사이즈 없음", "재입고 느림"],
        "wish": ["재고를 넉넉히 준비해 주세요", "재입고를 빨리 해 주세요", "품절 상품은 미리 표시해 주세요", "재입고 알림을 제대로 보내 주세요"],
        "compare": ["다른 곳에는 있는 물건이 여기는 늘 품절이에요", "재고는 다른 쇼핑몰이 더 넉넉한 것 같아요"],
    },
    "delivery_fast": {
        "direct": ["배송이 빨라서 좋아요", "주문하면 다음 날 바로 와요", "배송이 정말 빠릅니다", "새벽 배송이 편해요", "당일 배송이 돼서 만족해요",
                   "배송이 약속한 날에 정확히 와요", "배송 속도가 마음에 들어요"],
        "indirect": ["밤에 시켰는데 아침에 문 앞에 와 있었어요", "주문한 다음 날이면 받아 볼 수 있어요", "급할 때 시켜도 늦은 적이 없어요",
                     "기다릴 틈도 없이 도착해요", "퇴근하고 오면 벌써 와 있어요"],
        "short": ["배송 빠름", "빠른 배송", "다음 날 도착", "새벽 배송 굿", "배송 만족"],
        "clause": ["배송은 빨랐는데", "배송은 빠른데", "배송 속도는 좋은데", "물건은 금방 오는데"],
        "compare": ["다른 쇼핑몰보다 배송이 훨씬 빨라요", "배송 속도는 여기가 제일이에요", "다른 곳은 며칠 걸리는데 여기는 다음 날 와요"],
    },
    "price_low": {
        "direct": ["가격이 저렴해요", "다른 곳보다 싸서 좋아요", "할인을 자주 해서 좋아요", "가격이 합리적이에요", "가격 대비 만족스러워요",
                   "최저가인 경우가 많아요", "배송비가 무료라서 좋아요"],
        "indirect": ["같은 물건을 여기서 사면 몇 천 원은 아껴요", "장 보는 돈이 확실히 줄었어요", "부담 없이 살 수 있어요",
                     "세일 폭이 커서 살 맛이 나요", "비교해 보면 늘 여기가 제일 아래에 있어요"],
        "short": ["저렴함", "가격이 쌈", "싸요", "가성비 좋음", "가격 만족"],
        "clause": ["가격은 괜찮은데", "가격은 싼데", "가격은 마음에 드는데", "싸긴 한데"],
        "compare": ["다른 쇼핑몰보다 가격이 싸요", "가격은 여기가 제일 저렴해요", "같은 상품이 여기가 더 쌉니다"],
    },
    "variety": {
        "direct": ["상품 종류가 다양해요", "없는 게 없어서 좋아요", "원하는 상품이 다 있어요", "한 곳에서 다 살 수 있어서 편해요",
                   "브랜드가 다양해요", "상품이 많아서 고르는 재미가 있어요", "신상품이 자주 올라와요"],
        "indirect": ["다른 데서 못 구하던 것도 여기에는 있었어요", "여기저기 돌아다닐 필요 없이 한 번에 끝나요",
                     "찾는 건 웬만하면 다 나와요", "구경만 해도 시간이 금방 가요", "식품부터 가전까지 한 번에 주문했어요"],
        "short": ["종류 많음", "상품 다양", "없는 게 없음", "다양해서 좋음", "선택지가 많음"],
        "clause": ["상품은 다양한데", "종류는 많은데", "물건은 많은데", "고를 건 많은데"],
        "compare": ["다른 쇼핑몰보다 상품 종류가 훨씬 많아요", "다른 곳에 없는 상품이 여기에는 있어요"],
    },
    "app_easy": {
        "direct": ["앱이 쓰기 편해요", "결제가 간편해요", "화면이 보기 쉬워요", "주문 과정이 간단해요", "앱이 빠르고 깔끔해요",
                   "간편 결제가 돼서 좋아요", "주문 내역 확인이 쉬워요"],
        "indirect": ["몇 번만 누르면 주문이 끝나요", "처음 써 봤는데 헤매지 않았어요", "부모님도 혼자서 주문하세요",
                     "카드 번호를 매번 넣지 않아도 돼서 좋아요", "한 손으로도 금방 주문할 수 있어요"],
        "short": ["앱 편함", "결제 간편", "쓰기 쉬움", "화면이 깔끔", "주문이 쉬움"],
        "clause": ["앱은 쓰기 편한데", "결제는 간편한데", "화면은 보기 좋은데", "주문은 쉬운데"],
        "compare": ["다른 쇼핑몰 앱보다 쓰기 편해요", "주문 과정은 여기가 제일 간단해요"],
    },
    "cs_kind": {
        "direct": ["고객센터가 친절해요", "문의하면 답이 빨리 와요", "상담원이 친절하게 해결해 줬어요", "문제 생겼을 때 대응이 빨랐어요",
                   "교환을 바로 처리해 줘서 좋았어요", "고객 응대가 만족스러워요"],
        "indirect": ["물어보면 10분 안에 답이 와요", "잘못 온 물건을 말했더니 다음 날 바로 새로 보내 줬어요",
                     "끝까지 책임지고 알아봐 주셨어요", "전화하자마자 받아서 놀랐어요", "불편한 점을 말하니 바로 사과하고 조치해 줬어요"],
        "short": ["상담 친절", "답변 빠름", "응대 좋음", "친절함", "문의 대응 굿"],
        "clause": ["상담은 친절한데", "고객센터는 친절한데", "문의 답은 빠른데", "응대는 좋은데"],
        "compare": ["다른 곳보다 고객센터가 친절해요", "문의 답변은 여기가 제일 빨라요"],
    },
    "quality_good": {
        "direct": ["상품 품질이 좋아요", "사진이랑 똑같은 물건이 와요", "{item} 품질이 만족스러웠어요", "믿고 살 수 있어요", "신선한 상품이 와요",
                   "품질이 기대보다 좋았어요", "정품이라 안심돼요"],
        "indirect": ["받아 보니 화면에서 본 그대로였어요", "몇 달째 잘 쓰고 있어요", "과일이 싱싱하게 와서 좋았어요",
                     "하자 있는 물건을 받아 본 적이 없어요", "여러 번 빨아도 그대로예요"],
        "short": ["품질 좋음", "믿을 만함", "신선함", "품질 만족", "실물이 좋음"],
        "clause": ["품질은 좋은데", "물건은 좋은데", "상품은 마음에 드는데", "품질은 만족하는데"],
        "compare": ["다른 쇼핑몰보다 품질이 좋아요", "품질은 여기가 더 믿을 만해요"],
    },
    "coupon_good": {
        "direct": ["쿠폰을 자주 줘서 좋아요", "적립금이 많이 쌓여요", "멤버십 혜택이 좋아요", "할인 쿠폰이 쏠쏠해요", "이벤트가 많아요",
                   "포인트로 결제할 수 있어서 좋아요"],
        "indirect": ["매달 받는 걸로 배송비는 안 내고 있어요", "쌓인 걸로 지난번에 하나 공짜로 샀어요", "가입한 값은 충분히 뽑고 있어요",
                     "생일에 챙겨 주는 게 있어서 기분 좋았어요", "살 때마다 뭔가 돌려받는 느낌이에요"],
        "short": ["쿠폰 많음", "혜택 좋음", "적립 많이 됨", "이벤트 많음", "멤버십 만족"],
        "clause": ["쿠폰은 많이 주는데", "혜택은 좋은데", "적립은 잘 되는데", "이벤트는 많은데"],
        "compare": ["다른 쇼핑몰보다 혜택이 많아요", "쿠폰은 여기가 제일 자주 줘요"],
    },
}

EMPTY = ["없음", "없어요", "없습니다", "딱히 없어요", "특별히 없음", "잘 모르겠어요", ".", "x", "ㅇㅇ", "", "", "없음.", "글쎄요", "생각 안 남"]
GENERAL_POS = ["전반적으로 만족합니다", "잘 쓰고 있어요", "지금처럼만 해 주세요", "앞으로도 계속 이용할게요", "다 좋아요", "대체로 괜찮아요"]
GENERAL_NEG = ["전반적으로 아쉬워요", "예전보다 못한 것 같아요", "그냥 그래요", "딱히 좋은 점은 모르겠어요"]
GENERAL_SAME = ["크게 다른 점은 모르겠어요", "다 비슷비슷한 것 같아요", "별 차이 없어요", "다른 곳은 잘 안 써 봐서 모르겠어요"]
PREFIX = ["", "", "", "", "솔직히 ", "개인적으로는 ", "음 ", "일단 ", "저는 ", "요즘 "]
SUFFIX = ["", "", "", "", "", " ㅠㅠ", "..", "!", " 진짜", " ㅜ", "."]
SUFFIX_POS = ["", "", "", "", "", "!", ".", " ㅎㅎ", " 진짜", "~"]
JOIN = [" 그리고 ", ". 또 ", ". ", " 그리고 하나 더, ", ", "]


def pick(rng, weights):
    keys = list(weights)
    return rng.choices(keys, [weights[k] for k in keys])[0]


def has_final(word):
    """마지막 글자에 받침이 있는지 (조사 고르기용)."""
    ch = word[-1]
    if not ("가" <= ch <= "힣"):
        return False
    return (ord(ch) - ord("가")) % 28 != 0


def fill(rng, text, item_group):
    item = rng.choice(ITEMS[item_group])
    text = text.replace("{days}", rng.choice(DAYS))
    text = text.replace("{item}이(가)", item + ("이" if has_final(item) else "가"))
    text = text.replace("{item}를(을)", item + ("을" if has_final(item) else "를"))
    return text.replace("{item}", item)


def typo(rng, text):
    """가끔 띄어쓰기를 빼거나 흔한 줄임 표현으로 바꾼다."""
    r = rng.random()
    if r < 0.05:
        return text.replace(" ", "")
    if r < 0.09:
        return text.replace("너무", "넘").replace("진짜", "ㄹㅇ")
    if r < 0.12:
        return text.replace("어요", "어여").replace("해요", "해여")
    if r < 0.14:
        return text.replace("했어요", "햇어요").replace("됐어요", "됫어요").replace("않", "안")
    return text


def sentence(rng, topic, kind_weights, group, prefix=True):
    bank = BANK[topic]
    kind = pick(rng, {k: w for k, w in kind_weights.items() if k in bank})
    text = fill(rng, rng.choice(bank[kind]), group)
    if kind != "short":
        text = (rng.choice(PREFIX) if prefix else "") + text + rng.choice(SUFFIX_POS if topic in POS else SUFFIX)
    return typo(rng, text)


def make_respondent(rng, idx):
    age = pick(rng, {"20대": 28, "30대": 34, "40대": 24, "50대 이상": 14})
    gender = pick(rng, {"여성": 56, "남성": 44})
    job_w = {"20대": {"직장인": 45, "학생": 40, "자영업": 3, "주부": 2, "기타": 10},
             "30대": {"직장인": 68, "학생": 3, "자영업": 9, "주부": 12, "기타": 8},
             "40대": {"직장인": 55, "학생": 1, "자영업": 16, "주부": 20, "기타": 8},
             "50대 이상": {"직장인": 35, "학생": 0.5, "자영업": 22, "주부": 28, "기타": 14.5}}[age]
    job = pick(rng, job_w)
    if job == "주부" and gender == "남성" and rng.random() < 0.85:
        job = pick(rng, {"직장인": 70, "자영업": 20, "기타": 10})
    period = pick(rng, {"6개월 미만": 18, "6개월~1년": 22, "1~3년": 38, "3년 이상": 22})
    group = pick(rng, {"식품": 26, "패션": 24, "생활용품": 22, "가전·디지털": 14, "뷰티": 14})
    device = pick(rng, {"모바일 앱": 68, "모바일 웹": 14, "PC": 18} if age != "50대 이상" else {"모바일 앱": 48, "모바일 웹": 16, "PC": 36})
    member = pick(rng, {"가입": 38, "미가입": 62})
    refund = rng.random() < (0.34 if group == "패션" else 0.2)

    # 응답자가 겪은 일 (프로필에 따라 확률이 다르다)
    p = {"delivery_late": 0.13, "packaging_bad": 0.08, "refund_hard": 0.03, "cs_bad": 0.08, "price_high": 0.11,
         "app_bug": 0.08, "quality_bad": 0.09, "search_hard": 0.06, "coupon_bad": 0.07, "stock_out": 0.06,
         "delivery_fast": 0.26, "price_low": 0.2, "variety": 0.2, "app_easy": 0.15, "cs_kind": 0.07,
         "quality_good": 0.14, "coupon_good": 0.1}
    if job == "직장인":
        p["delivery_late"] += 0.05
        p["cs_bad"] += 0.03
    if age == "30대":
        p["delivery_late"] += 0.03
    if refund:
        p["refund_hard"] = 0.42
    if group == "패션":
        p["quality_bad"] += 0.06
        p["stock_out"] += 0.06
    if group == "식품":
        p["packaging_bad"] += 0.07
        p["delivery_late"] += 0.03
    if group == "가전·디지털":
        p["price_high"] += 0.05
    if age == "50대 이상":
        p["app_bug"] += 0.05
        p["search_hard"] += 0.08
        p["app_easy"] -= 0.07
    if job == "학생":
        p["price_high"] += 0.1
        p["coupon_bad"] += 0.04
    if member == "가입":
        p["coupon_good"] += 0.12
        p["delivery_fast"] += 0.08
    if period == "3년 이상":
        p["coupon_bad"] += 0.07
    if device == "모바일 앱":
        p["app_bug"] += 0.02
    topics = {t for t, prob in p.items() if rng.random() < prob}
    for neg, pos in OPPOSITE.items():
        if neg in topics and pos in topics:
            topics.discard(pos if rng.random() < 0.6 else neg)

    def score(base, minus, plus):
        v = base + rng.choice([-1, 0, 0, 0, 1])
        v -= 2 if minus in topics else 0
        v += 1 if plus in topics else 0
        return SCALE5[max(0, min(4, v))]

    q2 = score(3, "delivery_late", "delivery_fast")
    q3 = score(3, "quality_bad", "quality_good")
    q4 = score(2, "price_high", "price_low")
    q5 = score(2, "cs_bad", "cs_kind")
    q6 = score(3, "app_bug", "app_easy")
    negs = len(topics & set(NEG))
    poss = len(topics & set(POS))
    overall = max(0, min(4, 2 + (1 if poss > negs else 0) + (1 if poss >= 2 else 0) - (1 if negs >= 2 else 0) - (1 if negs > poss else 0) + rng.choice([-1, 0, 0, 1])))
    again = max(0, min(4, overall + rng.choice([-1, 0, 0, 1])))
    recommend = max(0, min(4, overall + rng.choice([-1, -1, 0, 0, 1])))
    q8 = "해당 없음" if not refund else SCALE5[max(0, min(4, (1 if "refund_hard" in topics else 3) + rng.choice([-1, 0, 0, 1])))]

    row = {
        "respondent_id": f"R{idx:04d}", "age_group": age, "gender": gender, "job": job, "usage_period": period,
        "q1": SCALE5[overall], "q2": q2, "q3": q3, "q4": q4, "q5": q5, "q6": q6,
        "q7": "있음" if refund else "없음", "q8": q8,
        "q9": pick(rng, {"주 1회 이상": 24, "월 2~3회": 38, "월 1회": 24, "그보다 적음": 14}),
        "q10": group, "q11": device, "q12": member,
        "q13": pick(rng, {"5만원 미만": 22, "5~10만원": 34, "10~30만원": 32, "30만원 이상": 12}),
        "q14": QUESTIONS[13]["options"][again], "q15": QUESTIONS[14]["options"][recommend],
    }
    return row, topics, group


def make_answers(rng, topics, group):
    """주관식 5문항의 답과, 답마다 담긴 주제를 만든다."""
    pos = [t for t in POS if t in topics]
    neg = [t for t in NEG if t in topics]
    rng.shuffle(pos)
    rng.shuffle(neg)
    answers, labels = {}, {}

    def put(qid, text, used):
        answers[qid] = text
        labels[qid] = used

    # q16 만족스러웠던 점
    if pos and rng.random() < 0.9:
        use = pos[: 2 if len(pos) > 1 and rng.random() < 0.3 else 1]
        text = rng.choice(JOIN).join(sentence(rng, t, {"direct": 50, "indirect": 30, "short": 20}, group) for t in use)
        put("q16", text, use)
    elif rng.random() < 0.3:
        put("q16", rng.choice(GENERAL_POS), [])
    else:
        put("q16", rng.choice(EMPTY), [])

    # q17 불편했던 점 (가끔 "좋은 점은 ~인데 + 불편한 점" 형태)
    if neg and rng.random() < 0.92:
        use = neg[: 2 if len(neg) > 1 and rng.random() < 0.35 else 1]
        clause_pos = [t for t in pos if "clause" in BANK[t]]
        if clause_pos and rng.random() < 0.22:
            p = clause_pos[0]
            text = rng.choice(BANK[p]["clause"]) + " " + sentence(rng, use[0], {"direct": 70, "indirect": 30}, group, prefix=False)
            put("q17", text, [p, use[0]])
        else:
            text = rng.choice(JOIN).join(sentence(rng, t, {"direct": 42, "indirect": 38, "short": 20}, group) for t in use)
            put("q17", text, use)
    else:
        put("q17", rng.choice(EMPTY), [])

    # q18 개선되었으면 하는 점
    if neg and rng.random() < 0.7:
        t = neg[-1] if rng.random() < 0.5 else neg[0]
        put("q18", typo(rng, rng.choice(PREFIX[:6]) + rng.choice(BANK[t]["wish"])), [t])
    elif rng.random() < 0.2:
        put("q18", rng.choice(GENERAL_POS[2:4] + ["지금도 충분히 좋아요"]), [])
    else:
        put("q18", rng.choice(EMPTY), [])

    # q19 다른 쇼핑몰과 다른 점
    pool = [t for t in pos + neg if "compare" in BANK[t]]
    if pool and rng.random() < 0.55:
        t = rng.choice(pool)
        put("q19", typo(rng, rng.choice(BANK[t]["compare"]) + rng.choice(SUFFIX_POS[:7] if t in POS else SUFFIX[:8])), [t])
    elif rng.random() < 0.35:
        put("q19", rng.choice(GENERAL_SAME), [])
    else:
        put("q19", rng.choice(EMPTY), [])

    # q20 그 밖에 하고 싶은 말
    r = rng.random()
    if neg and r < 0.18:
        t = rng.choice(neg)
        put("q20", sentence(rng, t, {"direct": 40, "indirect": 60}, group), [t])
    elif pos and r < 0.3:
        t = rng.choice(pos)
        put("q20", sentence(rng, t, {"direct": 50, "indirect": 50}, group) + " " + rng.choice(GENERAL_POS[:4]), [t])
    elif r < 0.45:
        put("q20", rng.choice(GENERAL_POS if len(pos) >= len(neg) else GENERAL_NEG), [])
    else:
        put("q20", rng.choice(EMPTY), [])
    return answers, labels


def main():
    rng = random.Random(SEED)
    os.makedirs(OUT, exist_ok=True)
    rows, all_labels = [], {}
    for i in range(1, N + 1):
        row, topics, group = make_respondent(rng, i)
        answers, labels = make_answers(rng, topics, group)
        row.update(answers)
        rows.append(row)
        all_labels[row["respondent_id"]] = {q: t for q, t in labels.items() if t}

    survey = {
        "survey_id": "shop-2026",
        "title": "온라인 쇼핑몰 이용 만족도 설문 (가상 데이터)",
        "note": "수업 과제용으로 지어낸 가상 설문입니다. 실제 응답이 아닙니다.",
        "profile": PROFILE,
        "questions": QUESTIONS,
    }
    with open(os.path.join(OUT, "questions.json"), "w", encoding="utf-8") as f:
        json.dump(survey, f, ensure_ascii=False, indent=2)
    fields = ["respondent_id"] + [p["id"] for p in PROFILE] + [q["id"] for q in QUESTIONS]
    with open(os.path.join(OUT, "responses.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(OUT, "labels.json"), "w", encoding="utf-8") as f:
        json.dump({"topics": TOPIC_NAMES, "labels": all_labels}, f, ensure_ascii=False)

    # 요약 출력
    subj = [q["id"] for q in QUESTIONS if q["type"] == "subjective"]
    texts = [r[q] for r in rows for q in subj]
    filled = [t for t in texts if t.strip() and t not in EMPTY]
    print(f"응답자 {len(rows)}명, 주관식 답 {len(texts)}개, 내용 있는 답 {len(filled)}개, 서로 다른 답 {len(set(filled))}개")
    counts = {}
    for labels in all_labels.values():
        seen = {t for ts in labels.values() for t in ts}
        for t in seen:
            counts[t] = counts.get(t, 0) + 1
    for t, n in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {TOPIC_NAMES[t]}: {n}명")


if __name__ == "__main__":
    main()
