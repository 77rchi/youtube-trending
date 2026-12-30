import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import requests

# 20개 핵심 카테고리 + 미분류 격리(etc)
GENRES = [
    ("variety", "🎬 예능·토크", "방송예능, 웹예능, 토크쇼, 연애프로그램, 인터뷰"),
    ("comedy", "🎭 코미디·상황극", "스케치코미디, 콩트, 패러디, 몰래카메라, 개그"),
    ("idol", "✨ 아이돌·K팝", "아이돌 그룹, 신인 아이돌, 자컨, 직캠, 컴백, 안무, 팬미팅"),
    ("music", "🎵 음악·연주·라이브", "뮤직비디오, 노래 커버, 라이브, 밴드, 클래식, 피아노·악기 연주, 플레이리스트"),
    ("movie", "🍿 영화·드라마", "영화 리뷰, 결말포함, 드라마 리뷰·해석, OTT 신작, 예고편"),
    ("anime", "🎌 애니·웹툰", "애니메이션, 만화, 웹툰 리뷰, 버튜버, 피규어, 서브컬처"),
    ("game", "🎮 게임·e스포츠", "PC·콘솔·모바일 게임, 신작 게임 리뷰·실황, e스포츠 경기"),
    ("food", "🍜 먹방·요리·술", "먹방, 요리 레시피, 맛집 투어, 카페·디저트, 위스키·전통주·술"),
    ("travel", "✈️ 여행·캠핑·아웃도어", "국내외 여행, 오지여행, 캠핑, 차박, 등산, 낚시, 아웃도어"),
    ("vlog", "📷 일상·브이로그", "자취, 직장인, 학생, 커플, 육아, 루틴 등 일상 브이로그"),
    ("fashion", "💄 패션·뷰티", "코디, 룩북, 쇼핑 하울, 의류, 메이크업, 화장품, 스킨케어, 헤어"),
    ("tech", "📱 IT·AI·가전", "스마트폰, 노트북, 가전제품 리뷰, 인공지능, 개발·코딩, 전자기기"),
    ("car", "🚗 자동차·탈것", "자동차 시승기, 전기차, 바이크, 철도·기차, 항공기, 블랙박스"),
    ("economy", "💰 경제·주식·부동산", "주식, 반도체·기업 투자, 부동산, 금리·환율, 금융시장, 재테크, 코인"),
    ("science", "🔬 과학·역사·지식", "과학·우주·공학, 세계사·한국사, 인문학, 철학, 심리학, 독서·공부·외국어"),
    ("life", "🛠️ 집·DIY·취미·직업", "건축·인테리어, 복원·공예·DIY, 미술·사진·디자인, 극한·희귀직업, 공장"),
    ("nature", "🐾 동물·식물·자연", "강아지·고양이·야생동물, 반려식물·가드닝, 어항 물생활, 귀농·농사"),
    ("health", "💪 운동·건강·의학", "헬스, 러닝, 다이어트, 홈트, 의학 정보, 의사 설명, 건강 상식"),
    ("sports", "⚽ 스포츠", "야구, 축구, 배구, 농구, 골프, 배드민턴 등 경기 하이라이트 및 선수 소식"),
    ("news", "🌍 시사·사건·미스터리", "뉴스, 정치, 국제정세, 밀리터리, 탐사보도, 범죄사건, 미스터리·괴담"),
    ("etc", "📌 기타·새 화제", "위 20개에 딱 맞지 않는 신규 밈이나 복합 화제"),
]

ALL_GENRE_KEYS = {g[0] for g in GENRES}
_GENRE_GUIDE = "\n".join(f"- {k}: {label} ({desc})" for k, label, desc in GENRES)

# 20개 분야 순환 탐색용 정밀 시드 (하루 4회 회전)
_SEED_SETS = [
    [
        ("웹예능 토크쇼", "variety"), ("스케치코미디 상황극", "comedy"), ("아이돌 자컨 컴백", "idol"),
        ("영화 리뷰 결말포함", "movie"), ("맛집 먹방 레시피", "food"), ("세계여행 캠핑 등산", "travel"),
        ("IT 가전 AI 리뷰", "tech"), ("주식 경제 부동산 전망", "economy"), ("과학 우주 역사 다큐", "science"),
        ("인테리어 복원 극한직업", "life"), ("강아지 고양이 야생동물", "nature"), ("시사 탐사보도 미스터리", "news"),
    ],
    [
        ("라이브 커버 클래식 연주", "music"), ("애니메이션 웹툰 리뷰", "anime"), ("신작 게임 리뷰 e스포츠", "game"),
        ("자취 일상 브이로그", "vlog"), ("패션 코디 메이크업 뷰티", "fashion"), ("자동차 시승기 전기차", "car"),
        ("심리학 독서 공부법", "science"), ("헬스 러닝 의사 건강정보", "health"), ("프로야구 축구 하이라이트", "sports"),
        ("식물 가드닝 물생활 귀농", "nature"), ("밀리터리 국제정세 사건", "news"), ("드라마 리뷰 넷플릭스", "movie"),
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

# API 미설정/오류 시 동작하는 경량 규칙 폴백
_FALLBACK_KW = {
    "economy": ["주식", "증권", "금융", "코스피", "나스닥", "삼전", "하이닉스", "부동산", "금리", "환율", "재테크", "비트코인"],
    "sports": ["프로야구", "kbo", "손흥민", "이강인", "김민재", "오타니", "이정후", "국가대표", "k리그", "v리그", "하이라이트"],
    "game": ["게임", "롤토체스", "발로란트", "마인크래프트", "메이플", "로스트아크", "페이커", "e스포츠", "스팀게임", "닌텐도"],
    "idol": ["아이돌", "직캠", "컴백", "자컨", "안무연습", "뮤직뱅크", "인기가요", "쇼케이스"],
    "music": ["뮤직비디오", "official mv", "플레이리스트", "노래모음", "커버곡", "라이브", "피아노", "클래식", "오케스트라", "임윤찬"],
    "comedy": ["스케치코미디", "상황극", "콩트", "개그", "코미디", "몰래카메라"],
    "variety": ["웹예능", "토크쇼", "핑계고", "살롱드립", "짠한형", "유퀴즈", "런닝맨", "나는솔로", "예능"],
    "movie": ["영화리뷰", "결말포함", "드라마리뷰", "넷플릭스", "티빙", "예고편", "웹드라마"],
    "anime": ["애니메이션", "애니리뷰", "웹툰", "만화리뷰", "성우", "지브리", "버튜버"],
    "travel": ["여행", "캠핑", "차박", "등산", "한라산", "낚시", "백패킹", "호캉스"],
    "food": ["먹방", "레시피", "맛집", "요리", "위스키", "전통주", "하이볼", "베이킹", "편의점신상"],
    "fashion": ["패션", "코디", "룩북", "메이크업", "화장품", "올리브영", "스킨케어", "의류", "향수"],
    "tech": ["언박싱", "갤럭시", "아이폰", "맥북", "노트북", "인공지능", "챗지피티", "코딩", "개발자", "가전"],
    "car": ["자동차", "시승기", "전기차", "중고차", "바이크", "오토바이", "철도", "기차", "블랙박스"],
    "science": ["과학", "우주", "물리학", "역사", "세계사", "한국사", "심리학", "뇌과학", "철학", "책리뷰", "영어공부"],
    "life": ["인테리어", "건축", "집들이", "리모델링", "복원", "목공", "공예", "극한직업", "공장", "그림그리기", "사진"],
    "nature": ["강아지", "고양이", "반려견", "야생동물", "식물", "가드닝", "어항", "물생활", "귀농", "농사"],
    "health": ["헬스", "러닝", "마라톤", "다이어트", "필라테스", "의학", "건강정보", "영양제", "의사"],
    "news": ["뉴스", "속보", "시사", "탐사보도", "밀리터리", "국회", "국제정세", "미스터리", "괴담", "범죄사건", "미제사건"],
    "vlog": ["브이로그", "vlog", "모닝루틴", "자취일상"],
}

_CAT_FALLBACK = {
    "1": "movie", "2": "car", "10": "music", "15": "nature", "17": "sports",
    "19": "travel", "20": "game", "23": "comedy", "24": "variety",
    "25": "news", "28": "tech",
}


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


def classify_genre_rule(snippet: Dict, topic_urls: Optional[List[str]] = None) -> str:
    cat_id = str(snippet.get("categoryId", "0"))
    title = (snippet.get("title") or "").lower()
    channel = (snippet.get("channelTitle") or "").lower()
    scores: Dict[str, float] = {}
    for g_key, kws in _FALLBACK_KW.items():
        pts = sum(6.0 for kw in kws if kw in title) + sum(2.5 for kw in kws if kw in channel)
        if pts > 0:
            scores[g_key] = pts
    if scores:
        best_g, best_s = max(scores.items(), key=lambda x: x[1])
        if best_s >= 5.0:
            return best_g
    return _CAT_FALLBACK.get(cat_id, "etc")


def _call_gemini_batch(api_key: str, batch: List[Dict]) -> Optional[Dict[str, Dict]]:
    items_payload = [
        {
            "id": x["id"],
            "title": x["title"][:90],
            "ch": x["ch"][:40],
            "desc": re.sub(r"https?://\S+", "", x.get("desc", ""))[:100].replace("\n", " "),
            "cat": x.get("cat", "0"),
            "yt_topics": [u.rsplit("/", 1)[-1] for u in x.get("topics", [])[:4]],
        }
        for x in batch
    ]

    prompt = (
        "너는 한국 유튜브 영상 분류 전문가다. 아래 영상 목록을 보고 각 영상의 실제 내용에 가장 정확한 카테고리 코드(g) 1개와 "
        "핵심 화제 주제(tp)를 JSON으로 반환하라.\n\n"
        "[카테고리 목록]\n"
        f"{_GENRE_GUIDE}\n\n"
        "[분류 규칙]\n"
        "1. 유튜버의 평소 장르가 아니라 '이 영상 자체의 실제 주제'로 분류하라. (예: 먹방 유튜버가 한라산 등반하면 travel, 주식 방송에서 삼성전자 언급하면 economy)\n"
        "2. 신인 아이돌·신작 게임·새 유행어·신규 사건도 문맥과 소속사/채널 성격으로 정확히 판별하라.\n"
        "3. tp는 이 영상이 다루는 구체적인 신규 화제·작품·인물·사건명(2~10자 한국어, 예: '흑백요리사2', '임윤찬', '원달러환율', '신인그룹명')이 명확할 때만 적고, 평범한 일상이면 빈 문자열(\"\")로 두라.\n"
        "4. 반드시 아래와 같은 JSON 객체만 출력하라:\n"
        '{"영상ID": {"g": "카테고리코드", "tp": "핵심주제"}, ...}\n\n'
        f"[영상 목록]\n{json.dumps(items_payload, ensure_ascii=False)}"
    )

    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }

    for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            res = requests.post(url, params={"key": api_key}, json=body, timeout=45)
            if res.status_code == 404:
                continue
            if res.status_code != 200:
                print(f"[경고] Gemini({model}) HTTP {res.status_code}: {res.text[:160]}")
                return None
            data = res.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except Exception as e:
            print(f"[경고] Gemini({model}) 호출 실패: {e}")
            continue
    return None


def classify_batch_with_gemini(items: List[Dict], batch_size: int = 35, max_batches: int = 10) -> Dict[str, Tuple[str, str]]:
    """신규/미분류 영상을 Gemini API로 배치 분류하여 {video_id: (genre, topic)} 반환"""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not items:
        return {}

    results: Dict[str, Tuple[str, str]] = {}
    targets = items[: batch_size * max_batches]

    for i in range(0, len(targets), batch_size):
        batch = targets[i : i + batch_size]
        parsed = _call_gemini_batch(api_key, batch)
        if not parsed:
            break
        for vid, info in parsed.items():
            if not isinstance(info, dict):
                continue
            g = str(info.get("g", "etc")).strip()
            if g not in ALL_GENRE_KEYS:
                g = "etc"
            tp = str(info.get("tp", "")).strip()[:14]
            tp = re.sub(r"^[#\s]+", "", tp)
            results[vid] = (g, tp)
        if i + batch_size < len(targets):
            time.sleep(1.5)

    return results
