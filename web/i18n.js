"use strict";
// Korean is the source language. Only authored interface copy and known indicator
// names go through this catalog; articles and user-entered text stay untouched.
const EN_COPY = {
  // 서버가 영어 HTML(기본·?lang=en)을 낼 때 정적 첫 문구에도 쓰는 말(server.py _english_body)
  "한국·미국 주식, 한눈에.": "Korean & US stocks, at a glance.", "터미널 열기": "Open dashboard",
  "한국 시장 핵심": "Korea market essentials", "한국 수출·일정": "Korea exports & events", "한국 교역 지도": "Korea trade map",
  "배치 편집": "Edit", "관세청 수출입 현황(잠정치)": "Korea Customs Service preliminary trade data",
  "데이터 수집 상태": "Data collection status", "투자 아이디어 분류": "Idea categories", "우선주 괴리율": "Preferred-share discount",
  "한국 대기업 그룹(재벌)의 상장 계열사를 누가 얼마나 가졌는지. 지분은 각 회사 정기보고서의 최대주주 현황(DART)입니다.":
    "Who owns the listed companies of Korea's big business groups (chaebol). Stakes come from each company's latest periodic report on DART (largest shareholder and related parties).",
  "괴리율 = 1 − 우선주 값 ÷ 보통주 값. 우선주는 의결권이 없어 보통주보다 싸게 거래됩니다.":
    "Discount = 1 − preferred price ÷ common price. Preferred shares carry no voting rights, so they usually trade below common shares.",
  "한국 반도체 수출 동향 · Worker's Terminal": "Korea Semiconductor Exports: Latest Export Value Index Change · Worker's Terminal",
  "한국 반도체 수출금액지수의 최신 변화는?": "What is the latest change in Korea's semiconductor export value index?",
  "최신 관측월": "Latest observation",
  "반도체 수출금액지수의 전년 동월 대비 변화": "Year-over-year change in the semiconductor export value index",
  "새 자료를 가져오지 못해 마지막 관측값을 표시합니다.": "The latest fetch failed; showing the last available observation.",
  "최신 월별 관측값입니다. 이후 수정될 수 있습니다.": "Latest reported monthly observation; it may be revised.",
  "현재 월별 관측값을 사용할 수 없습니다.": "The monthly observation is currently unavailable.",
  "자료를 사용할 수 없습니다.": "Data unavailable.",
  "이 수치는 무엇을 뜻하나요?": "What does this figure mean?",
  "이 값은 한국은행 ECOS의 월별 반도체 수출금액지수를 같은 달 1년 전과 비교한 변화율입니다. 실제 수출액(미 달러), 수출 물량, 통관 잠정치가 아닙니다.":
    "This is the year-over-year change in the Bank of Korea ECOS monthly semiconductor export value index. It is not export revenue in US dollars, shipment volume, or a customs preliminary release.",
  "산식": "Formula",
  "(해당 월 수출금액지수 ÷ 전년 동월 지수 − 1) × 100": "(current month index ÷ index for the same month one year earlier − 1) × 100",
  "이 지표는 수출액 자체를 제공하지 않습니다. 실제 월별 수출액과 통관 기준 자료는 관세청의 수출입 무역통계를 확인하세요.":
    "This indicator does not report export revenue itself. For monthly export amounts and customs-based trade data, consult the Korea Customs Service trade statistics.",
  "· 월별 수출금액지수, 품목 반도체(통계표 403Y001, 항목 3091AA).":
    " · Monthly export value index, semiconductor item (table 403Y001, item 3091AA).",
  "출처": "Source",
  "한국은행 ECOS": "Bank of Korea ECOS",
  "기준월과 원출처를 함께 인용하세요. 최신 관측은 이후 수정될 수 있습니다. 이 자료는 투자 조언이 아닙니다.":
    "Cite the observation month and original source. The latest observation may be revised. This is not investment advice.",
  "관련 페이지": "Related pages", "한국 · 반도체 · 월별 자료": "Korea · Semiconductors · Monthly data",
  "한국 산업·교역·반도체 자료": "Korean industry, trade and semiconductor data", "관세청": "Korea Customs Service",
  "더 보기": "More",
  "대시보드 카테고리": "Dashboard categories", "세계 유동성": "Global liquidity", "투자자": "Investors",
  "이름 또는 티커 검색": "Search by name or ticker",
  "기준": "As of", "마지막 표본": "Last sample", "수집": "Fetched", "작성": "Written", "정리": "Updated", "마감": "Close:", "기준금리 기준": "Policy rate as of", "일정표 기준": "Calendar as of",
  "메뉴": "Menu", "카테고리": "Categories", "브리핑": "Briefing", "관심": "Watchlist", "시장": "Market", "뉴스": "News", "일정": "Calendar",
  "공포탐욕": "Fear & Greed", "금리·물가": "Rates & CPI", "대장주": "Market leaders", "주요 지수": "Key indices",
  "종목·지표 검색 → 종목 화면": "Find stocks or indicators", "종목 검색": "Search stocks and indicators",
  "회사용 화면": "Office view", "엑셀": "Sheet", "메일": "Mail",
  "누르면 업무 화면처럼 바뀝니다. ` 키(숫자 1 왼쪽)로 터미널과 오갑니다": "Switch to an office-style view. Press ` (left of 1) to go back and forth.",
  "하루 브리핑 노선": "Daily briefing schedule (KST)", "출근": "Pre-open", "장중": "Live", "퇴근": "Close",
  "출퇴근 3분 브리핑": "Three-minute market briefing", "불러오는 중": "Loading…", "불러오는 중…": "Loading…",
  "업데이트 예정": "Pending update", "이 탭의 자료는 다음 업데이트 때 채워집니다.": "This tab fills in at the next data update.",
  "AI 요약": "AI summary", "AI 번역": "AI translation", "시장 온도": "Market temperature", "온도 계산법": "How the score is calculated",
  "공포": "Fear", "탐욕": "Greed", "중립": "Neutral", "극단적 공포": "Extreme fear", "극단적 탐욕": "Extreme greed",
  "이번 주": "This week", "미국장": "US market", "시장 현황": "Market overview", "코스피 전망": "KOSPI outlook", "국내": "Korea", "미국": "US", "수급": "Investor flows",
  "공포탐욕지수": "Fear & Greed Index", "자료: CNN · 실질 공포탐욕지수": "Sources: CNN · Real Fear & Greed Index",
  "반도체 공포탐욕지수": "Semiconductor Fear & Greed", "계산법": "Methodology",
  "묶음 점수의 평균(업황은 무게 0.5)이 시장 점수, 미국·국내 평균이 이 지수입니다. 재료는 지난 3년 안의 위치(백분위)로 0~100, 종목 폭과 RSI는 원래 값 그대로입니다.": "Each market score averages its groups (industry conditions have half weight). The index averages Korea and the US. Inputs use three-year percentile ranks from 0 to 100, except breadth and RSI, which use their raw values.",
  "+ 추가": "+ Add", "종목·지표 (예: 삼성전자, 환율, 공포탐욕)": "Stock or indicator (e.g. KOSPI, USD)",
  "종목·지표 검색": "Search stocks and indicators", "자주 찾는 지표": "Popular indicators",
  "해외 핵심 기사": "World headlines", "이전 기사": "Previous article", "다음 기사": "Next article", "핵심 이슈": "Top stories",
  "금리": "Rates", "나라": "Country", "물가": "Inflation", "1년 전보다": "Year over year", "아파트 공포탐욕지수": "Apartment Fear & Greed",
  "자료: 원토피아": "Source: Wontopia", "ETF 섹터": "ETF sectors", "전체 보기 →": "View all →",
  "주요 일정": "Upcoming events", "일정 종류": "Event type", "전체": "All", "경제": "Economic", "실적": "Earnings",
  "투자 권유가 아닙니다.": "Not investment advice.", "생활": "Economy", "탭": "Tabs",
  "터미널": "Terminal", "← 터미널": "← Terminal", "한국 리서치": "Korea Research", "리서치": "Research", "온체인": "On-chain", "온체인 주식": "Stocks on-chain", "백테스트": "Backtest", "기간": "Period", "오늘": "Today", "1개월": "1 month", "3개월": "3 months",
  "미국 신호": "US signal", "최소 등락 폭 (%)": "Minimum move (%)", "왕복 거래비용 (%)": "Round-trip cost (%)",
  "이름 또는 티커 검색": "Search by name or ticker",
  "섹터 값은 ETF 등락률의 중앙값 · 변동성은 최근 20거래일 하루 평균 움직임 · 레버리지·인버스 제외": "Sector returns are median ETF returns. Volatility is the standard deviation of daily returns over 20 trading days. Leveraged and inverse ETFs are excluded.",
  "정보 제공용이며 투자 권유가 아닙니다. 시세는 늦을 수 있습니다.": "For information only, not investment advice. Quotes may be delayed.",
  "출처": "Sources", "네이버 증권": "Naver Finance", "ETF 섹터 · worker's terminal": "ETF sectors · worker's terminal",
  "출근 브리핑": "Before Korea opens", "출근길 브리핑": "Before Korea opens", "장중 브리핑": "Korea market live",
  "퇴근 브리핑": "Korea close recap", "퇴근길 브리핑": "Korea close recap", "주말 브리핑": "Weekly recap",
  "미 증시 마감": "US market close", "국내 증시 진행 중": "Korean market open", "국내 증시 마감": "Korean market close",
  "한 주 정리": "Weekly recap", "주말 사이 소식": "Weekend news", "간밤 미국장 휴장": "US market closed overnight",
  "출근하면서 꼭 보자": "Before the open: must-reads", "장중에 꼭 보자": "Intraday must-reads", "퇴근하면서 꼭 보자": "After the close: must-reads",
  "주말에 꼭 보자": "Weekend must-reads", "꼭 볼 뉴스": "Must-reads", "거래 중": "Trading",
  "현재가": "Price", "등락": "Change", "30일": "30 days", "값": "Value", "지수": "Indices", "환율 (원)": "FX (KRW)",
  "금리·유가·코인": "Rates, oil & crypto", "환율": "FX", "심리": "Sentiment", "원자재": "Commodities", "코인": "Crypto",
  "코스피": "KOSPI", "코스닥": "KOSDAQ", "나스닥": "Nasdaq", "다우": "Dow Jones", "공포지수": "Volatility index",
  "달러": "USD", "원/달러": "USD/KRW", "달러 환율": "USD/KRW", "엔 환율(100엔)": "100 JPY/KRW",
  "유로 환율": "EUR/KRW", "위안 환율": "CNY/KRW", "홍콩달러 환율": "HKD/KRW", "원": "KRW", "원/엔(100엔)": "100 JPY/KRW", "원/유로": "EUR/KRW", "원/위안": "CNY/KRW",
  "미 국채 10년": "US 10Y Treasury", "미 국채 2년": "US 2Y Treasury", "미 국채 장단기 금리차 (10Y-2Y)": "US Treasury 10Y–2Y spread",
  "미 연준 광의 달러지수": "Fed broad dollar index", "기준금리": "BOK policy rate",
  "예금 금리": "Deposit rate", "주담대 금리": "Mortgage rate", "신용대출 금리": "Personal loan rate", "국고채 3년": "Korea 3Y Treasury", "국고채 10년": "Korea 10Y Treasury", "한미 10년 금리차": "KR–US 10Y spread",
  "소비자물가": "CPI", "생활물가": "Living costs", "근원물가": "Core CPI", "미국 기준금리": "Fed funds rate",
  "미국 30년 주담대": "US 30Y mortgage", "미국 소비자물가": "US CPI", "미국 근원물가": "US core CPI", "유가(WTI)": "WTI crude", "비트코인": "Bitcoin",
  "공포탐욕지수(CNN)": "CNN Fear & Greed", "실질 공포탐욕 S&P 500": "Real Fear & Greed: S&P 500", "실질 공포탐욕 나스닥 100": "Real Fear & Greed: Nasdaq 100",
  "반도체 공포탐욕(미국)": "US semiconductor sentiment", "반도체 공포탐욕(국내)": "Korean semiconductor sentiment", "서울 아파트 공포탐욕": "Seoul apartment sentiment",
  "기존 · CNN": "Classic · CNN", "실질 · S&P 500": "Real · S&P 500", "실질 · 나스닥 100": "Real · Nasdaq 100",
  "미국 묶음": "US components", "국내 묶음": "Korean components", "추세": "Trend", "변동성": "Volatility", "종목 폭": "Breadth", "자금 흐름": "Flows", "업황": "Industry conditions",
  "미국 · 필라델피아 반도체": "US · Philadelphia Semiconductor", "국내 · KODEX 반도체": "Korea · KODEX Semiconductor",
  "125일 평균 대비": "Relative to 125-day average", "1년 고점 대비": "Relative to 1-year high", "RSI(14일)": "14-day RSI",
  "20일 변동성(낮을수록 탐욕)": "20-day volatility (lower = greed)", "VIX(50일 평균 대비, 낮을수록 탐욕)": "VIX vs. 50-day average (lower = greed)",
  "50일선 위 종목 비율": "Share above 50-day average", "52주 신고가 근처 − 신저가 근처": "Near 52-week highs minus lows",
  "상대 강도(60일)": "60-day relative strength", "오른 날 거래대금 비중(20일)": "Trading value on up days (20 days)",
  "외국인 보유율 20일 변화": "20-day change in foreign ownership", "반도체 수출 1년 전 대비": "Semiconductor exports, year over year",
  "한미 금리차": "Korea–US rate spread", "한국 − 미국(상단)": "Korea minus US upper bound", "예금(정기)": "Term deposit", "주담대": "Mortgage",
  "신용대출": "Personal loan", "30년 주담대": "30Y mortgage", "오른 섹터": "Gaining sectors", "내린 섹터": "Declining sectors", "없음": "None",
  "외국인": "Foreign", "기관": "Institutional", "개인": "Retail", "금·원자재": "Gold & commodities", "채권": "Bonds", "2차전지": "Batteries",
  "친환경에너지": "Clean energy", "원유·에너지": "Oil & energy", "반도체": "Semiconductors", "전력·원자력": "Power & nuclear", "조선": "Shipbuilding",
  "방산·우주": "Defense & space", "로봇": "Robotics", "바이오·헬스": "Biotech & health", "자동차": "Automotive", "금융": "Financials",
  "건설·소재": "Construction & materials", "게임·콘텐츠": "Gaming & media", "화장품·소비": "Beauty & consumer", "AI·빅테크": "AI & big tech",
  "배당·커버드콜": "Dividends & covered calls", "중국": "China", "일본": "Japan", "인도·신흥국": "India & emerging markets", "미국 지수": "US indices", "글로벌": "Global", "국내 지수": "Korean indices",
  "전체 터미널 보기": "Open full terminal", "간단히 보기": "Compact view", "투자 심리": "Market sentiment", "실질 공포탐욕": "Real Fear & Greed",
  "반도체 공포탐욕": "Semiconductor sentiment", "나스닥 100": "Nasdaq 100", "자세히": "Details", "편집": "Edit", "추가": "Add",
  "같이 보면 좋은 지표": "Related indicators", "시장 온도 · 100점 만점": "Market temperature · out of 100",
  "다음 일정": "Next events", "국내 이슈": "Korean news", "해외 기사": "World news", "일정·실적": "Calendar & earnings",
  "환율·금리": "FX & rates", "환율 · 달러 지수": "FX & broad dollar index", "같이 보기": "Compare", "섹터": "Sectors", "환율 · 금리 · 유가 · 코인": "FX, rates, oil & crypto",
  "생활 경제": "Everyday economy", "이 터미널": "This terminal", "합계": "Combined", "새벽": "Early morning", "밤": "Evening", "밤~새벽": "Overnight", "오전": "AM", "오후": "PM",
  "달러와 외국인": "USD & foreign flows", "미국 금리와 기술주": "US yields & tech stocks", "공포를 재는 세 잣대": "Three measures of fear",
  "미국과 한국 반도체": "US & Korean semiconductors", "유가 · 물가 · 금리": "Oil, inflation & rates", "기준금리와 내 금리": "Policy & personal rates",
  "외국인(코스피)": "Foreign flows (KOSPI)", "미 10년 금리": "US 10Y yield", "CNN 공포탐욕": "CNN Fear & Greed", "미국 반도체": "US semis", "국내 반도체": "Korean semis", "유가": "Oil",
  "달러 값, 외국인 매매, 코스피는 서로 영향을 주고받습니다. 같이 보면 오늘 코스피가 왜 움직였는지 보입니다.": "The dollar, foreign flows and the KOSPI influence one another. Read them together to put today's move in context.",
  "금리가 오르면 기술주에 부담이 될 수 있습니다. 경기가 좋아 둘이 함께 오르는 때도 있어 같이 봐야 합니다.": "Higher yields can weigh on tech stocks, but a stronger economy can lift both.",
  "VIX가 오르면 공포탐욕지수는 공포 쪽으로 가는 경우가 많습니다. 셋이 엇갈리면 한쪽이 과한 것일 수 있습니다.": "A rising VIX often coincides with more fear. When the measures diverge, one may be overstating the move.",
  "미국 반도체 분위기가 다음 날 국내 반도체와 코스피로 이어지기도 합니다.": "US semiconductor sentiment sometimes carries over to Korean chip stocks and the KOSPI the next day.",
  "기름값이 물가를, 물가가 기준금리를 움직이는 길입니다. 물가는 한 달에 한 번 나옵니다.": "Oil prices feed into inflation, which influences policy rates. Inflation is reported monthly.",
  "기준금리가 바뀌면 예금·주담대 금리가 뒤따라 움직이는 경우가 많습니다.": "Deposit and mortgage rates often follow changes in the policy rate.",
  "데이터 모으는 중": "Collecting data…", "데이터를 모으는 중입니다.": "Collecting market data…",
  "데이터를 불러오지 못했습니다.": "Could not load data.", "연결이 안 됩니다. 잠시 뒤 다시 시도합니다.": "Unable to connect. Retrying shortly.",
  "AI 표시 글은 생성형 AI(Google Gemini)가 공개 시세·기사로 쓴 것이라 틀릴 수 있습니다.": "Items marked AI were generated by Google Gemini from public quotes and articles and may contain errors.",
  "문의하기": "Contact us", "보내기": "Send", "개인정보처리방침": "Privacy policy", "문의 내용": "Message",
  "궁금한 점이나 고쳤으면 하는 점을 적어 주세요": "Enter your question or feedback", "답장 받을 이메일": "Reply email",
  "답장 받을 이메일 (안 적어도 됩니다)": "Reply email (optional)", "답장용 이메일 수집·이용에 동의합니다(받은 날부터 1년 뒤 삭제)": "I consent to my email being used for a reply and deleted one year after receipt.",
  "문의 내용을 적어 주세요.": "Please enter a message.", "이메일을 적으면 수집·이용 동의가 필요합니다.": "Please consent to the use of your email address.",
  "보내는 중…": "Sending…", "보냈습니다. 고맙습니다.": "Message sent. Thank you.", "보내지 못했습니다. 잠시 뒤 다시 시도해 주세요.": "Could not send. Please try again shortly.",
  "보내지 못했습니다. 연결을 확인해 주세요.": "Could not send. Check your connection.", "이메일 주소를 다시 확인해 주세요.": "Please check your email address.",
  "잠시 뒤 다시 보내 주세요.": "Please try again later.", "오늘은 문의를 더 받을 수 없습니다. 내일 다시 보내 주세요.": "The daily message limit has been reached. Please try again tomorrow.",
  "1000자 안으로 줄여 주세요.": "Use 1,000 characters or fewer.", "데이터 없음": "No data",
  "엔(100엔)": "JPY (100 yen)", "유로": "EUR", "위안": "CNY", "업비트": "Upbit", "코인베이스": "Coinbase", "크라켄": "Kraken", "빗썸": "Bithumb", "구글 뉴스": "Google News",
  "한국은행 ECOS": "Bank of Korea ECOS", "뉴욕 연준": "New York Fed", "미 노동통계국(BLS)": "US Bureau of Labor Statistics", "프레디맥": "Freddie Mac",
  "한국은행 ECOS(통계청 소비자물가지수)": "Bank of Korea ECOS (Statistics Korea CPI)", "미 노동통계국(BLS) · FRED": "US Bureau of Labor Statistics via FRED",
  "원토피아 아파트 공포탐욕지수": "Wontopia Apartment Fear & Greed Index", "실질 공포탐욕지수": "Real Fear & Greed Index",
  "코스피 vs 20일 평균": "KOSPI vs. 20-day average", "S&P 500 vs 20일 평균": "S&P 500 vs. 20-day average",
  "코스피 상승 종목 비율": "Share of KOSPI advancers", "상승 ÷ (상승 + 하락)": "Advancers ÷ (advancers + decliners)",
  "외국인 순매수": "Net foreign buying", "외국인 순매도": "Net foreign selling", "시가총액": "Market cap", "+1조 100점, -1조 0점": "+₩1tn scores 100; −₩1tn scores 0", "12 이하 100점, 35 이상 0점": "100 at 12 or below; 0 at 35 or above",
  "금통위 금리 결정": "Bank of Korea rate decision", "미 고용보고서": "US jobs report",
  "FOMC 금리 결정": "FOMC rate decision", "미 소비자물가(CPI)": "US Consumer Price Index (CPI)",
  "서울": "Seoul", "경기": "Gyeonggi", "인천": "Incheon", "부산": "Busan", "대구": "Daegu", "대전": "Daejeon",
  "광주": "Gwangju", "울산": "Ulsan", "세종": "Sejong", "강원": "Gangwon", "충북": "North Chungcheong", "충남": "South Chungcheong",
  "전북": "North Jeolla", "전남": "South Jeolla", "경북": "North Gyeongsang", "경남": "South Gyeongsang", "제주": "Jeju",
  "미국 물가": "US prices", "비트코인(달러)": "Bitcoin (USD)", "FOMC 예측시장": "FOMC prediction market",
  "미국 CPI 예측시장": "US CPI prediction market", "수출 잠정치": "Preliminary exports", "외국인 종목 수급": "Foreign flows by stock",
  "품목별 수출": "Exports by product", "반도체 수출금액지수": "Chip export price index", "미국 주담대": "US mortgage rates",
  "코스피 수급": "KOSPI flows", "코스닥 수급": "KOSDAQ flows", "코스피 대장주": "KOSPI leaders", "미국 대장주": "US leaders",
  "미 10년물": "US 10Y", "WTI": "WTI", "시장 공포지수": "Market fear gauge", "실시간": "Real time",
  "외국인 투자자": "Foreign investors", "하루": "1D", "5일": "5D", "통화": "Currency", "수급 기준": "Flows as of",
  "국내 종목 등락을 원화 또는 달러 기준으로": "Show Korean stock moves in won or in US dollars",
  "코스피 시가총액 상위 50종목 · 네이버 증권": "Top 50 KOSPI stocks by market cap · Naver Finance",
  "주요 공시": "Key filings", "코스피 시가총액 상위 50종목 · 최근 7일 · DART": "Top 50 KOSPI stocks · last 7 days · DART (Korean filings)",
  "밤사이 미국에서 본 한국": "Korea in US trading", "공시": "Filings",
  "밸류업·주주환원": "Value-up & shareholder returns", "정렬": "Sort", "PBR 낮은 순": "Lowest P/B", "배당 높은 순": "Highest yield", "주주환원": "Payouts",
  "코스피 시가총액 상위 50종목 · 네이버 증권 · DART": "Top 50 KOSPI stocks · Naver Finance · DART",
  "한국 경제 신호": "Korea signals", "관세청 수출입 현황(잠정치) · 금융투자협회": "Korea Customs Service preliminary trade data · KOFIA",
  "지수·휴장": "Index & holidays", "핵심 숫자": "Key numbers", "최근 공시": "Recent filings",
  "최근 변화": "Recent changes", "각 항목은 자료마다 가장 최근 관측치이며 기준일을 함께 적습니다.": "Each item is the latest observation from its source, shown with its date.",
  "최근 20거래일 외국인 순매수(억 원)": "Foreign net buying, last 20 sessions", "종목 코드가 없습니다.": "No stock code given.",
  "종목을 찾지 못했습니다.": "Stock not found.", "밸류업": "Value-up", "수출": "Exports", "주식시장 신용": "Market credit", "공매도·대차": "Short selling & lending",
  "테마 지도": "Korea themes", "1주": "1W", "테마 값 = 대표 종목 등락의 평균 · 네이버 증권": "Theme value = average move of its representative stocks · Naver Finance",
  "한국 시장 101": "Korea 101", "대형주 목록": "Top Korean stocks", "그룹 지도": "Groups", "테마": "Themes",
  "달러로 본 지수": "Indices in US dollars", "외국인 순매수·순매도": "Foreign buying & selling",
  "90일": "90 days", "180일": "180 days", "365일": "365 days", "730일": "730 days", "1095일": "1095 days", "상승": "Up", "하락": "Down",
  "주주환원 발표": "Shareholder-return announcements", "순매수": "Net buying", "순매도": "Net selling", "증권사 목표주가": "Analyst price targets",
  "광고": "Advertisement", "기간별 평가액": "Value over time", "종목 이름 또는 티커 검색": "Search for a company or ticker", "정치·정책 분류": "Issue types",
  "코스피 ETF": "KOSPI ETF", "코스닥 ETF": "KOSDAQ ETF", "ETF": "ETF", "지표": "Indicator",
};

// 언어: 주소의 ?lang=en|ko|zh(공유·검색 노출용, 고르면 기억) → 이 브라우저에 기억한 선택 → 영어(기본).
// 토스 미니앱 안에선 늘 한국어로 시작한다(PT_TOSS는 toss-config.js가 먼저 정한다)
// 중국어(간체)는 영어 화면 위에 얹는다: 숫자·단위·서버가 주는 글(…_en)은 영어 화면과 같고, 화면 문구만 번역표(i18n-zh.js)로 바꾼다.
// 그래서 다른 파일은 '영어인가'가 아니라 '한국어인가'(language === "ko")만 묻는다.
const LANGS = window.PT_TOSS ? ["ko", "en"] : ["ko", "en", "zh"];  // 토스 미니앱 묶음엔 중국어 번역표가 없다
const HTML_LANG = { ko: "ko", en: "en", zh: "zh-Hans" };
let language = window.PT_TOSS ? "ko" : "en";
(() => {
  let q = null, stored = null;
  try { q = new URLSearchParams(location.search).get("lang"); } catch (_) { /* 주소 없음 */ }
  try { stored = localStorage.getItem("pt.lang"); } catch (_) { /* storage is optional */ }
  if (LANGS.includes(q)) {
    language = q;
    try { localStorage.setItem("pt.lang", q); } catch (_) { /* 이번 화면만 */ }
  } else if (LANGS.includes(stored)) language = stored;
})();
document.documentElement.lang = HTML_LANG[language];
// 서버가 다음 화면부터 첫 HTML을 이 언어로 주게 쿠키에도 적는다(server.py localize). 토스 미니앱은 서버 HTML을 안 쓴다
function rememberLanguage() {
  if (window.PT_TOSS) return;
  try { document.cookie = `pt_lang=${language};path=/;max-age=31536000;samesite=lax`; } catch (_) { /* 쿠키 없이도 화면은 바뀐다 */ }
}
try { if (new URLSearchParams(location.search).get("lang") || localStorage.getItem("pt.lang")) rememberLanguage(); } catch (_) { /* 저장소 없음 */ }
// 중국어 번역표: 중국어를 고른 사람만 받는다(i18n-zh.js가 window.PT_ZH에 둔다). 열쇠는 한국어 원문 또는 영어 문구.
// 다 받기 전이나 번역이 없는 글은 영어로 보인다
let ZH_COPY = window.PT_ZH || null, ZH_RULES = null, zhLoading = null;
const zhMemo = new Map();
function useChinese() {
  ZH_COPY = window.PT_ZH || {};
  ZH_RULES = (window.PT_ZH_RULES || []).map(([source, template]) => [new RegExp(source), template]);
  zhMemo.clear();
}
if (ZH_COPY) useChinese();
function loadChinese() {
  if (ZH_COPY) return Promise.resolve();
  zhLoading = zhLoading || new Promise((done) => {
    const s = document.createElement("script");
    s.src = window.PT_ZH_SRC || "i18n-zh.js";
    s.onload = () => { useChinese(); done(); };
    s.onerror = () => { zhLoading = null; done(); };
    document.head.append(s);
  });
  return zhLoading;
}
const englishCopy = (ko) => Object.hasOwn(EN_COPY, ko) ? EN_COPY[ko] : ko;
// 번역표에서 통째로 찾는다(앞뒤 공백은 떼고 찾아 도로 붙인다). 없으면 null
function chineseExact(text) {
  if (typeof text !== "string") return null;
  if (Object.hasOwn(ZH_COPY, text)) return ZH_COPY[text];
  const key = text.trim();
  return key !== text && key && Object.hasOwn(ZH_COPY, key) ? text.replace(key, () => ZH_COPY[key]) : null;
}
// 변수가 든 영어 문구("As of Dec 30")는 규칙(PT_ZH_RULES)으로 옮긴다. 괄호에 잡힌 말도 번역표에 있으면 바꾼다
function chineseRule(en) {
  if (typeof en !== "string" || !ZH_RULES.length || en.length > 400) return en;
  if (zhMemo.has(en)) return zhMemo.get(en);
  const key = en.trim();
  let out = en;
  for (const [pattern, template] of ZH_RULES) {
    const m = pattern.exec(key);
    if (!m) continue;
    const zh = template.replace(/\{(\d+)\}/g, (_, i) => chineseExact(m[i] || "") ?? (m[i] || ""));
    out = en.replace(key, () => zh);  // 함수로 넣는다: 잡힌 말에 $&·$' 같은 글자가 있어도 그대로
    break;
  }
  if (zhMemo.size > 4000) zhMemo.clear();
  zhMemo.set(en, out);
  return out;
}
const chineseCopy = (ko, en) => (!ZH_COPY ? en : chineseExact(ko) ?? chineseExact(en) ?? chineseRule(en));
const t = (ko, en = englishCopy(ko)) => (language === "ko" ? ko : language === "zh" ? chineseCopy(ko, en) : en);
// 서버가 영어로만 주는 글·API에 쓰는 언어(중국어 화면도 영어 자료를 쓴다)
const dataLang = () => (language === "ko" ? "ko" : "en");
// 서버가 영어판(…_en)을 같이 주는 글(브리핑·이슈·일정 설명): 영어 화면이면 영어판, 없으면 한국어 원문.
// langOf는 그 글의 lang 속성(읽어 주기·글꼴이 맞게)
// 아직 수집 전인 점수(시장 온도 등): '-- /100' 대신 뜻이 분명한 말
const pendingText = () => t("업데이트 예정", "Pending update");
// 중국어 화면: 짧은 이름(공시 종류·테마)은 번역표에 있으면 중국어로, 긴 글(브리핑·기사)은 영어판 그대로
const enOr = (ko, en) => (language === "ko" || !en ? ko : language === "zh" && ZH_COPY ? chineseExact(ko) ?? chineseExact(en) ?? en : en);
const langOf = (ko, en) => (language === "ko" || !en ? "ko" : language === "zh" && ZH_COPY && (chineseExact(ko) ?? chineseExact(en)) != null ? "zh-Hans" : "en");
// 종목·ETF 이름: 영어 화면이면 서버의 name_en(서버도 모르면 한국어 이름 그대로)
const nameOf = (x) => (!x ? "" : language === "zh" && ZH_COPY && chineseExact(x.name || "") != null ? chineseExact(x.name)
  : language !== "ko" && x.name_en ? x.name_en : t(x.name || ""));
// 서버가 한국어 단위로 적어 보낸 값을 영어 화면에선 영어식으로: +5,733억 → +₩573.3bn · 50점 → 50 · 1,324.9원 → ₩1,324.9
function tv(s) {
  if (language === "ko" || typeof s !== "string") return s;
  const m = s.trim().match(/^([+\-−]?)\s*(?:([\d,]+)조)?\s*(?:([\d,]+)억)?\s*(?:원)?$/);
  if (m && (m[2] || m[3])) {
    const n = (k) => Number((k || "0").replace(/,/g, ""));
    const bn = (n(m[2]) * 10000 + n(m[3])) / 10;
    return `${m[1] === "-" ? "−" : m[1]}₩${bn.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}bn`;
  }
  return s.replace(/^([+\-]?[\d,.]+)점$/, "$1").replace(/^([\d,.]+)\s?원$/, "₩$1")
    .replace(/^([\d,.]+)만 원$/, (_, v) => `₩${(Number(v.replace(/,/g, "")) * 1e4).toLocaleString("en-US")}`);
}

// Bind only the original HTML (before live data) or an authored form. Updating
// text nodes in place preserves inline icons, links, focus and unsent input.
function bindStaticCopy(root) {
  const setters = [];
  // 서버가 영어로 바꿔 보낸 첫 문구(원문은 data-ko·data-ko-<속성>): 한국어를 고르면 원문으로 되돌린다
  for (const el of root.querySelectorAll("[data-ko]")) {
    // 서버가 옮긴 글 마디(번역표의 영어와 같은 것). 앞에 ': ' 같은 다른 글 마디가 있어도 그걸 고르지 않는다
    const texts = [...el.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE && n.data.trim());
    const node = texts.find((n) => n.data.trim() === englishCopy(el.dataset.ko).trim()) || texts[0];
    if (!node) continue;
    const en = node.data, ko = en.replace(en.trim(), el.dataset.ko);
    const key = el.dataset.ko, shown = en.trim();
    setters.push(() => { node.data = language === "ko" ? ko : language === "zh" ? en.replace(shown, () => chineseCopy(key, shown)) : en; });
  }
  for (const attr of ["aria-label", "title", "placeholder"]) {
    for (const el of root.querySelectorAll(`[data-ko-${attr}]`)) {
      const en = el.getAttribute(attr), ko = el.getAttribute(`data-ko-${attr}`);
      setters.push(() => el.setAttribute(attr, language === "ko" ? ko : language === "zh" ? chineseCopy(ko, en) : en));
    }
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode, original = node.data, key = original.trim();
    if (Object.hasOwn(EN_COPY, key)) setters.push(() => { node.data = original.replace(key, t(key)); });
    // 영문 짝(data-l="en")으로 따로 써 둔 글: 중국어 화면에선 영어 문구를 열쇠로 번역표를 찾는다
    else if (key && node.parentElement.closest('[data-l="en"]')) {
      setters.push(() => { node.data = language === "zh" ? original.replace(key, () => chineseCopy(key, key)) : original; });
    }
  }
  for (const el of root.querySelectorAll("[aria-label], [title], [placeholder]")) {
    for (const attr of ["aria-label", "title", "placeholder"]) {
      const key = el.getAttribute(attr);
      if (Object.hasOwn(EN_COPY, key)) setters.push(() => el.setAttribute(attr, t(key)));
    }
  }
  const paint = () => setters.forEach((set) => set());
  paint();
  document.addEventListener("pt:language", paint);
}
bindStaticCopy(document.body);
// server.py LANG_GUARD가 다른 언어 HTML을 가려 두었다면, 각 쪽 js가 첫 문구를 다 칠한 뒤(DOMContentLoaded) 보인다.
// 중국어는 번역표까지 받은 뒤에 보인다(LANG_GUARD가 1.5초 뒤엔 어쨌든 보이게 한다)
(() => {
  const show = () => document.documentElement.classList.remove("lang-swap");
  const ready = () => (language === "zh" ? loadChinese().then(show) : show());
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready); else ready();
  if (language === "zh") loadChinese().then(() => { if (language === "zh") document.dispatchEvent(new Event("pt:language")); });
})();

// 언어 버튼: 지금 언어를 뺀 나머지 두 언어를 버튼 둘로 보인다(한국어 화면 = EN·中, 영어 = 한·中, 중국어 = 한·EN).
// 둘째 버튼은 여기서 만든다(토스 미니앱은 한국어·영어만)
const LANG_BUTTON = { ko: ["한", "한국어로 전환"], en: ["EN", "Switch to English"], zh: ["中", "切换到中文"] };
function setLanguage(next) {
  if (!LANGS.includes(next) || next === language) return;
  language = next;
  document.documentElement.lang = HTML_LANG[language];
  try { localStorage.setItem("pt.lang", language); } catch (_) { /* still works for this page */ }
  rememberLanguage();
  document.dispatchEvent(new Event("pt:language"));
  if (language === "zh" && !ZH_COPY) loadChinese().then(() => { if (language === "zh") document.dispatchEvent(new Event("pt:language")); });
}
function initLanguage(btn) {
  const more = LANGS.length > 2 ? document.createElement("button") : null;
  if (more) {
    more.type = "button"; more.className = btn.className; more.id = "languageBtnMore";
    btn.after(more);
  }
  const buttons = [btn, more].filter(Boolean);
  const paint = () => {
    const others = LANGS.filter((l) => l !== language);
    buttons.forEach((b, i) => {
      const to = others[i] || others[0];
      b.dataset.to = to;
      b.textContent = LANG_BUTTON[to][0];
      b.lang = HTML_LANG[to];
      b.title = LANG_BUTTON[to][1];
      b.setAttribute("aria-label", b.title);
    });
  };
  for (const b of buttons) {
    b.addEventListener("click", () => {
      const focused = document.activeElement === b;
      setLanguage(b.dataset.to);
      if (focused && document.activeElement !== b) b.focus({ preventScroll: true });
    });
  }
  document.addEventListener("pt:language", paint);
  paint();
}
