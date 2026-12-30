import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

# 30개 정밀 장르 + 미분류 격리 버킷(etc)
GENRES = [
    ("sketch", "🎭 스케치코미디", [
        "스케치코미디", "상황극", "콩트", "개그콘서트", "코미디빅리그", "숏박스", "너덜트",
        "빠더너스", "피식대학", "별놈들", "싱글벙글", "빵송국", "하이픽션", "폭씨네",
        "몰래카메라", "개그맨", "코미디언", "스탠드업", "코미디",
    ]),
    ("variety", "🎬 웹예능·토크", [
        "웹예능", "토크쇼", "핑계고", "살롱드립", "짠한형", "워크맨", "전과자", "유퀴즈",
        "런닝맨", "나영석", "채널십오야", "십오야", "침착맨", "라디오스타", "나혼자산다",
        "놀면뭐하니", "환승연애", "솔로지옥", "나는솔로", "지구오락실", "아는형님",
        "무한도전", "차쥐뿔", "동네스타", "예능프로그램",
    ]),
    ("idol", "✨ 아이돌·덕질", [
        "아이돌", "자체컨텐츠", "자컨", "직캠", "안무연습", "안무영상", "컴백무대", "쇼케이스",
        "팬미팅", "뮤직뱅크", "인기가요", "엠카운트다운", "고잉세븐틴", "에스파", "뉴진스",
        "아이브", "세븐틴", "라이즈", "르세라핌", "엔믹스", "투어스", "아일릿", "스트레이키즈",
        "보이넥스트도어", "제로베이스원", "키스오브라이프", "방탄소년단", "블랙핑크",
        "트와이스", "데이식스", "엔시티", "fancam", "dance practice",
    ]),
    ("movie", "🍿 영화·드라마", [
        "영화리뷰", "결말포함", "드라마리뷰", "영화추천", "영화줄거리", "드라마줄거리",
        "웹드라마", "단편영화", "넷플릭스", "디즈니플러스", "티빙", "쿠팡플레이",
        "공식예고편", "메인예고편", "지무비", "고몽", "리뷰엉이", "김시선", "백수골방", "박스오피스",
    ]),
    ("anime", "🎌 애니·웹툰", [
        "애니메이션", "애니리뷰", "애니추천", "만화리뷰", "만화추천", "웹툰리뷰", "웹툰", "성우더빙",
        "귀멸의칼날", "주술회전", "진격의거인", "나루토", "블리치", "지브리", "신작애니",
        "피규어", "프라모델", "건담", "코스프레", "극장판애니", "원피스만화",
    ]),
    ("food", "🍜 먹방·요리·술", [
        "먹방", "레시피", "맛집투어", "맛집추천", "편의점신상", "자취요리", "베이킹", "술안주",
        "위스키", "와인추천", "전통주", "칵테일", "하이볼", "백종원", "쯔양", "히밥", "성시경",
        "또간집", "풍자", "정육왕", "흑백요리사", "오마카세", "셰프", "노포맛집", "삼겹살",
        "국밥맛집", "라면레시피", "야식먹방", "디저트맛집", "카페투어", "미슐랭", "mukbang", "recipe",
    ]),
    ("travel", "✈️ 세계·오지여행", [
        "세계여행", "오지여행", "해외여행", "배낭여행", "일본여행", "도쿄여행", "오사카여행",
        "유럽여행", "동남아여행", "미국여행", "남미여행", "아프리카여행", "인도여행",
        "태국여행", "베트남여행", "대만여행", "여행브이로그", "여행유튜버", "기내식",
        "비즈니스석", "호캉스", "빠니보틀", "곽튜브", "원지의하루", "채코제", "길거리음식",
    ]),
    ("camp", "⛺ 캠핑·등산·낚시", [
        "캠핑브이로그", "솔로캠핑", "우중캠핑", "동계캠핑", "오토캠핑", "차박캠핑", "차박", "백패킹",
        "캠핑장", "캠핑요리", "등산", "트레킹", "산행", "바다낚시", "루어낚시", "선상낚시",
        "민물낚시", "서핑", "스쿠버다이빙", "프리다이빙", "부시크래프트", "캠핑", "낚시",
    ]),
    ("vlog", "📷 일상·브이로그", [
        "브이로그", "일상브이로그", "자취브이로그", "직장인브이로그", "대학생브이로그",
        "커플브이로그", "신혼브이로그", "육아브이로그", "모닝루틴", "나이트루틴",
        "자취일상", "미니멀라이프", "이사브이로그", "주말브이로그", "퇴근후일상",
    ]),
    ("home", "🏠 건축·인테리어", [
        "건축가", "건축물", "전원주택", "한옥", "리모델링", "인테리어", "집들이", "랜선집들이",
        "홈스타일링", "원룸꾸미기", "방꾸미기", "땅콩집", "협소주택", "단독주택",
        "아파트인테리어", "셀프인테리어", "가구추천", "조명인테리어",
    ]),
    ("game", "🎮 게임·e스포츠", [
        "리그오브레전드", "롤토체스", "발로란트", "배틀그라운드", "마인크래프트", "메이플스토리",
        "로스트아크", "스팀게임", "인디게임", "신작게임", "게임추천", "게임리뷰", "게임실황",
        "페이커", "오버워치", "fc온라인", "원신", "닌텐도스위치", "플레이스테이션", "플스5",
        "이스포츠", "e스포츠", "던파", "엘든링", "몬스터헌터", "minecraft", "valorant", "gameplay",
    ]),
    ("music", "🎵 음악·라이브", [
        "뮤직비디오", "official video", "official mv", "music video", "플레이리스트",
        "노래모음", "노동요", "라이브클립", "노래커버", "커버곡", "콘서트", "킬링보이스",
        "리무진서비스", "인디밴드", "밴드라이브", "버스킹", "싱어송라이터", "보컬커버",
        "live clip", "playlist", "lyrics",
    ]),
    ("inst", "🎻 악기·클래식·재즈", [
        "클래식음악", "오케스트라", "교향곡", "피아노연주", "피아노커버", "바이올린", "첼로",
        "통기타", "일렉기타", "기타연주", "드럼연주", "드럼커버", "베이스연주", "색소폰",
        "플루트", "국악", "가야금", "해금", "작곡강의", "화성학", "하이파이오디오", "연주회",
        "piano cover", "violin", "cello", "guitar cover", "jazz", "orchestra",
    ]),
    ("tech", "📱 IT·AI·가전", [
        "언박싱", "갤럭시", "아이폰", "아이패드", "맥북", "애플워치", "노트북추천", "노트북리뷰",
        "조립컴퓨터", "그래픽카드", "인공지능", "챗지피티", "제미나이", "클로드", "코딩강의",
        "프로그래밍", "개발자", "휴머노이드", "가전제품", "가전추천", "기계식키보드", "스마트홈",
        "잇섭", "언더케이지", "테크몽", "반도체", "스마트폰리뷰", "chatgpt", "macbook", "iphone",
    ]),
    ("car", "🚗 자동차·바이크·철도", [
        "자동차", "시승기", "전기차", "하이브리드", "중고차", "신차출시", "슈퍼카", "스포츠카",
        "바이크", "오토바이", "모토캠핑", "모토브이로그", "철도여행", "기차여행", "무궁화호",
        "여객기", "항공기", "자동차정비", "디테일링", "모트라인", "오토기어", "한상기",
        "현대차", "기아차", "테슬라", "포르쉐", "제네시스", "블랙박스", "한문철",
    ]),
    ("science", "🔬 과학·우주·공학", [
        "천문학", "물리학", "양자역학", "화학실험", "과학실험", "물리실험", "기계공학",
        "우주탐사", "우주다큐", "지구과학", "생명과학", "진화론", "안될과학", "궤도", "사물궁이",
        "로켓발사", "스페이스x", "블랙홀", "상대성이론", "핵융합", "과학다큐", "astronomy", "physics",
    ]),
    ("history", "🏛️ 역사·인문·철학", [
        "세계사", "한국사", "고고학", "유적지", "그리스신화", "조선시대", "조선왕조", "삼국지",
        "로마제국", "중세시대", "고대문명", "철학강의", "인문학", "지정학", "역사다큐",
        "전쟁사", "근현대사", "임진왜란", "세계대전", "황현필", "최태성", "썬킴", "벌거벗은세계사",
    ]),
    ("psych", "🧠 심리·뇌과학·관계", [
        "심리학", "심리테스트", "심리분석", "뇌과학", "정신건강의학과", "정신과전문의", "심리상담",
        "인간관계", "대화법", "동기부여", "자존감", "연애심리", "연애상담", "행동경제학",
        "가스라이팅", "나르시시스트", "번아웃", "정재승", "김경일", "오은영",
    ]),
    ("book", "📚 독서·공부·외국어", [
        "책리뷰", "책추천", "북튜브", "북튜버", "서평", "글쓰기", "공부법", "공부자극",
        "수능공부", "영어회화", "영어공부", "일본어공부", "일본어회화", "중국어공부",
        "스페인어", "외국어공부", "언어학", "세바시", "겨울서점", "인생책",
    ]),
    ("economy", "💰 경제·재테크", [
        "재테크", "미국주식", "국내주식", "주식투자", "부동산투자", "아파트청약", "기준금리",
        "환율전망", "연말정산", "연금저축", "거시경제", "슈카월드", "삼프로tv", "자산관리",
        "기업분석", "재무제표", "배당주", "비트코인", "월급관리", "부동산경매", "전세사기",
    ]),
    ("job", "🧰 극한·희귀직업", [
        "극한직업", "희귀직업", "직업탐구", "직업소개", "제조공정", "대량생산", "생산공정",
        "공장견학", "원양어선", "용접사", "배달기사", "택배기사", "소방관", "경찰관",
        "항공사파일럿", "면접꿀팁", "취업준비", "연봉공개", "현장직", "기술직", "중장비",
    ]),
    ("craft", "🛠️ 장인·복원·DIY", [
        "장인정신", "수공예", "목공", "가구제작", "가죽공예", "도자기공예", "대장간", "단조",
        "칼제작", "미니어처", "레진아트", "레진공예", "시계수리", "신발복원", "가방수선",
        "3d프린터", "3d프린팅", "뜨개질", "핸드메이드", "셀프수리", "복원영상",
        "restoration", "woodworking",
    ]),
    ("art", "🎨 미술·사진·디자인", [
        "그림그리기", "드로잉", "유화그리기", "수채화", "아크릴화", "스피드페인팅", "미술전시회",
        "미술관", "명화해설", "일러스트", "사진촬영", "카메라리뷰", "필름카메라", "스냅사진",
        "포토샵강좌", "영상편집", "프리미어프로", "타이포그래피", "캘리그라피", "drawing", "painting",
    ]),
    ("pet", "🐾 반려·야생동물", [
        "강아지", "고양이", "반려견", "반려묘", "야생동물", "동물농장", "파충류", "도마뱀",
        "앵무새", "동물원", "유기견", "유기묘", "동물구조", "수의사", "강형욱", "설채현",
        "반려견훈련", "심해생물", "해양생물", "정브르", "에그박사", "다흑", "곤충채집",
    ]),
    ("nature", "🌿 식물·농사·물생활", [
        "반려식물", "식물키우기", "가드닝", "분갈이", "정원가꾸기", "분재", "어항꾸미기", "물생활",
        "열대어", "테라리움", "팔루다리움", "비바리움", "귀농", "귀촌", "농사짓기", "텃밭가꾸기",
        "과수원", "양봉", "자연인", "수초어항", "aquascape", "terrarium", "gardening",
    ]),
    ("health", "💪 운동·건강·의학", [
        "헬스루틴", "보디빌딩", "웨이트트레이닝", "러닝", "마라톤", "수영강습", "클라이밍",
        "필라테스", "요가루틴", "스트레칭", "홈트레이닝", "다이어트식단", "바디프로필", "운동루틴",
        "의학정보", "건강정보", "건강상식", "영양제추천", "재활운동", "물리치료", "명의",
        "김종국", "말왕", "핏블리", "비온뒤", "닥터프렌즈",
    ]),
    ("fashion", "💄 패션·뷰티", [
        "패션하울", "룩북", "빈티지샵", "스니커즈", "향수추천", "메이크업", "화장품리뷰",
        "올리브영추천", "스킨케어", "피부관리", "헤어스타일", "바버샵", "퍼스널컬러",
        "남자코디", "여자코디", "데일리룩", "신발추천", "손목시계", "깡스타일리스트", "이사배", "레오제이",
    ]),
    ("mystery", "👻 미스터리·사건·공포", [
        "미스터리", "공포이야기", "공포실화", "괴담", "심령", "미제사건", "범죄사건", "실화사건",
        "사건파일", "그것이알고싶다", "꼬꼬무", "심야괴담회", "도시전설", "흉가체험",
        "디바제시카", "윤시원", "돌비공포라디오", "프로파일러", "표창원", "권일용",
    ]),
    ("world", "🌍 시사·밀리터리·국제", [
        "속보", "시사", "탐사보도", "국제정세", "밀리터리", "전투기", "항공모함", "핵무기",
        "군사력", "특수부대", "연합뉴스", "뉴스데스크", "뉴스룸", "뉴스특보", "국회",
        "mbcnews", "mbc 뉴스", "sbs 뉴스", "sbsnews", "kbs news", "kbs 뉴스", "jtbc news",
        "jtbc 뉴스", "채널a 뉴스", "mbn 뉴스", "ytn 뉴스",
    ]),
    ("sports", "⚽ 국내 스포츠", [
        "프로야구", "한국야구", "야구하이라이트", "국내축구", "k리그", "v리그", "손흥민",
        "이강인", "김민재", "황희찬", "이정후", "김하성", "류현진", "오타니", "프로배구",
        "김연경", "프로농구", "배드민턴", "안세영", "신유빈", "국가대표", "스포티비",
        "최강야구", "불꽃야구",
    ]),
    ("etc", "📌 기타·화제", []),
]

_GENRE_KEYS = {g[0] for g in GENRES if g[0] != "etc"}

_BOUNDARY_RE = {
    "idol": re.compile(r"\b(?:bts|nct|txt|qwer|riize|ive|aespa|newjeans|nmixx|illit|twice|blackpink)\b", re.I),
    "vlog": re.compile(r"\b(?:vlog|grwm)\b", re.I),
    "game": re.compile(r"\b(?:lol|tft|lck|t1|gta|fps|rpg|mmorpg|ps5|steam)\b", re.I),
    "music": re.compile(r"\b(?:mv|m/v|ost)\b", re.I),
    "tech": re.compile(r"\b(?:ai|it|pc|gpu|cpu|ssd|llm|gpt)\b", re.I),
    "car": re.compile(r"\b(?:bmw|suv|ev|ktx|srt)\b", re.I),
    "psych": re.compile(r"\b(?:mbti|adhd)\b", re.I),
    "book": re.compile(r"\b(?:ted|toeic|ielts)\b", re.I),
    "economy": re.compile(r"\b(?:etf|isa|irp|nasdaq|sp500)\b", re.I),
    "craft": re.compile(r"\b(?:diy|asmr)\b", re.I),
    "world": re.compile(r"\b(?:ytn|cnn|bbc)\b", re.I),
    "sports": re.compile(r"\b(?:kbo|kbl|kleague)\b", re.I),
}

# Google YouTube 공식 ML 토픽(topicDetails) -> 장르 가산점
_TOPIC_WEIGHTS = {
    "Video_game_culture": {"game": 6.5}, "Action_game": {"game": 6.5},
    "Role-playing_video_game": {"game": 6.5}, "Strategy_video_game": {"game": 6.5},
    "Action-adventure_game": {"game": 6.5}, "Simulation_video_game": {"game": 6.5},
    "Sports_game": {"game": 6.5}, "Puzzle_video_game": {"game": 6.5},
    "Food": {"food": 5.5}, "Tourism": {"travel": 4.5, "camp": 1.5},
    "Vehicle": {"car": 6.5}, "Pets": {"pet": 6.5}, "Technology": {"tech": 5.5},
    "Film": {"movie": 4.0}, "Television_program": {"variety": 2.5, "movie": 2.0},
    "Music": {"music": 4.0, "idol": 1.5}, "Pop_music": {"music": 3.5, "idol": 2.0},
    "Music_of_Asia": {"music": 3.0, "idol": 2.5}, "Hip_hop_music": {"music": 4.5},
    "Rock_music": {"music": 4.5}, "Independent_music": {"music": 4.5},
    "Classical_music": {"inst": 6.5}, "Jazz": {"inst": 6.5},
    "Sport": {"sports": 6.0}, "Association_football": {"sports": 6.5},
    "Baseball": {"sports": 6.5}, "Basketball": {"sports": 6.5},
    "Politics": {"world": 5.5}, "Military": {"world": 6.5},
    "Business": {"economy": 5.0}, "Health": {"health": 5.5},
    "Physical_fitness": {"health": 6.0}, "Fashion": {"fashion": 6.0},
    "Beauty": {"fashion": 6.0}, "Humour": {"sketch": 3.5, "variety": 2.0},
    "Visual_arts": {"art": 5.5}, "Hobby": {"craft": 2.0, "nature": 2.0, "camp": 2.0},
    "Lifestyle_(sociology)": {"vlog": 1.5, "home": 1.0},
}

_CAT_PRIORS = {
    "1": {"movie": 3.0, "anime": 2.5}, "2": {"car": 5.5},
    "10": {"music": 4.5, "idol": 2.0, "inst": 2.0}, "15": {"pet": 5.5},
    "17": {"sports": 6.0}, "19": {"travel": 3.5, "camp": 2.5},
    "20": {"game": 6.5}, "23": {"sketch": 3.5, "variety": 2.0},
    "24": {"variety": 2.0}, "25": {"world": 5.5},
    "28": {"tech": 2.5, "science": 2.5},
}

# 공식 카테고리가 명확한 영상의 오분류 방지 하드 게이트
_HARD_GATES = {
    "2": {"car", "camp", "travel", "craft"},
    "10": {"music", "idol", "inst"},
    "15": {"pet", "nature"},
    "17": {"sports", "health", "camp"},
    "20": {"game"},
    "25": {"world", "economy", "mystery", "sports", "tech", "health"},
}

_SEED_SETS = [
    [
        ("스케치코미디", "sketch"), ("세계여행 브이로그", "travel"), ("우주 과학 다큐", "science"),
        ("장인 복원", "craft"), ("랜선 집들이 인테리어", "home"), ("극한직업", "job"),
        ("미제사건 미스터리", "mystery"), ("클래식 피아노 연주", "inst"), ("영화 리뷰 결말포함", "movie"),
        ("야생동물 다큐", "pet"), ("자동차 시승기", "car"), ("세계사 역사 다큐", "history"),
        ("맛집 먹방", "food"), ("밀리터리 무기", "world"), ("어항 물생활", "nature"),
    ],
    [
        ("웹예능", "variety"), ("솔로 캠핑 차박", "camp"), ("심리학 뇌과학", "psych"),
        ("IT 가전 리뷰", "tech"), ("드로잉 그림 타임랩스", "art"), ("반려식물 가드닝", "nature"),
        ("애니메이션 리뷰", "anime"), ("요리 레시피", "food"), ("경제 주식 분석", "economy"),
        ("책 리뷰 북튜브", "book"), ("아이돌 자컨", "idol"), ("헬스 러닝 운동루틴", "health"),
        ("신작 게임 리뷰", "game"), ("인디밴드 라이브", "music"), ("패션 룩북 코디", "fashion"),
    ],
    [
        ("코미디 상황극", "sketch"), ("목공 가죽공예", "craft"), ("기차 철도 여행", "car"),
        ("과학 실험 공학", "science"), ("공장 제조공정", "job"), ("전원주택 건축", "home"),
        ("인문학 철학 강연", "history"), ("심야괴담회 공포실화", "mystery"), ("배낭여행 길거리음식", "travel"),
        ("강아지 고양이 수의사", "pet"), ("탐사보도 다큐멘터리", "world"), ("자취 일상 브이로그", "vlog"),
        ("기타 재즈 연주", "inst"), ("드라마 리뷰", "movie"), ("프로야구 하이라이트", "sports"),
    ],
    [
        ("등산 낚시", "camp"), ("정신과 인간관계 상담", "psych"), ("영어회화 공부법", "book"),
        ("필름카메라 사진", "art"), ("AI 인공지능 코딩", "tech"), ("의사 건강정보", "health"),
        ("위스키 전통주 안주", "food"), ("부동산 재테크", "economy"), ("귀농 텃밭 농사", "nature"),
        ("미니어처 레진공예", "craft"), ("킬링보이스 커버곡", "music"), ("메이크업 뷰티", "fashion"),
        ("웹툰 만화 리뷰", "anime"), ("토크쇼 예능", "variety"), ("국내 축구 하이라이트", "sports"),
    ],
]

_now_utc = datetime.now(timezone.utc)
_slot = (_now_utc.timetuple().tm_yday * 4 + _now_utc.hour // 6) % len(_SEED_SETS)
SEARCH_SEEDS_A = _SEED_SETS[_slot]
SEARCH_SEEDS_B = _SEED_SETS[_slot]

FOREIGN_SPORTS_RE = re.compile(
    r"\b(nba|nfl|mlb|nhl|ufc|epl|premier league|champions league|"
    r"laliga|la liga|serie a|bundesliga|ligue 1|espn|sky sports|f1|formula 1)\b",
    re.IGNORECASE,
)


def is_korean_video(snippet: Dict) -> bool:
    audio = (snippet.get("defaultAudioLanguage") or "").lower()
    default = (snippet.get("defaultLanguage") or "").lower()
    if audio.startswith("ko") or default.startswith("ko"):
        return True
    if re.search(r"[가-힣]", snippet.get("title", "")) or re.search(r"[가-힣]", snippet.get("channelTitle", "")):
        return True
    return len(re.findall(r"[가-힣]", snippet.get("description", ""))) >= 8


def is_foreign_sports(cat_id: str, kr_flag: int, title: str, channel: str) -> bool:
    if kr_flag == 1:
        return False
    return cat_id == "17" or bool(FOREIGN_SPORTS_RE.search(f"{title} {channel}"))


def classify_genre(
    snippet: Dict,
    topic_urls: Optional[List[str]] = None,
    hint: Optional[str] = None,
) -> str:
    cat_id = str(snippet.get("categoryId", "0"))
    title = (snippet.get("title") or "").lower()
    channel = (snippet.get("channelTitle") or "").lower()
    desc_raw = re.sub(r"https?://\S+", "", (snippet.get("description") or "")[:220]).lower()
    tags_blob = " ".join(str(t).lower() for t in (snippet.get("tags") or [])[:20])

    scores: Dict[str, float] = {}

    for url in (topic_urls or []):
        slug = str(url).rsplit("/", 1)[-1]
        for g_key, pts in _TOPIC_WEIGHTS.get(slug, {}).items():
            scores[g_key] = scores.get(g_key, 0.0) + pts

    for g_key, pts in _CAT_PRIORS.get(cat_id, {}).items():
        scores[g_key] = scores.get(g_key, 0.0) + pts

    for g_key, _, keywords in GENRES:
        if not keywords:
            continue
        t_h = sum(1 for kw in keywords if kw in title)
        c_h = sum(1 for kw in keywords if kw in channel)
        d_h = sum(1 for kw in keywords if kw in desc_raw)
        g_h = sum(1 for kw in keywords if kw in tags_blob)

        pat = _BOUNDARY_RE.get(g_key)
        if pat:
            t_h += len(set(pat.findall(title)))
            c_h += len(set(pat.findall(channel)))
            d_h += len(set(pat.findall(desc_raw)))
            g_h += len(set(pat.findall(tags_blob)))

        pts = t_h * 6.0 + c_h * 5.5 + min(d_h * 2.2, 4.4) + min(g_h * 1.0, 3.0)
        if pts > 0:
            scores[g_key] = scores.get(g_key, 0.0) + pts

    allowed = _HARD_GATES.get(cat_id)
    if allowed:
        scores = {k: v for k, v in scores.items() if k in allowed}

    if hint and hint in _GENRE_KEYS and scores.get(hint, 0.0) >= 3.0:
        scores[hint] += 1.0

    if scores:
        best_genre, best_score = max(scores.items(), key=lambda x: x[1])
        if best_score >= 5.0:
            return best_genre

    return "etc"
