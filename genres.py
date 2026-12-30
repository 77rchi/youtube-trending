import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import requests

GENRES = [
    ("variety", "🎬 예능·토크", "방송예능, 웹예능, 토크쇼, 인터뷰, 연예인·크리에이터 토크 생방송(라방), 연애프로그램"),
    ("comedy", "🎭 코미디·상황극", "스케치코미디, 콩트, 패러디, 몰래카메라, 개그"),
    ("idol", "✨ 아이돌·K팝", "아이돌 그룹, 신인 아이돌, 자컨, 직캠, 컴백 무대, 안무 연습, 팬미팅"),
    ("music", "🎵 음악·공연·연주", "뮤직비디오, 음원, 노래 커버, 콘서트·무대 공연, 밴드, 클래식·피아노·악기 연주, 플레이리스트 (일반 토크 생방송 제외)"),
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
    ("science", "🔬 과학·역사·지식", "과학·우주·공학, 세계사·한국사 다큐, 인문학, 철학, 심리학, 독서·공부·외국어"),
    ("life", "🛠️ 집·DIY·취미·직업", "건축·인테리어, 복원·공예·DIY, 미술·사진·디자인, 극한·희귀직업, 공장"),
    ("nature", "🐾 동물·식물·자연", "강아지·고양이·야생동물, 반려식물·가드닝, 어항 물생활, 귀농·농사"),
    ("health", "💪 운동·건강·의학", "헬스, 러닝, 다이어트, 홈트, 의학 정보, 의사 설명, 건강 상식"),
    ("sports", "⚽ 스포츠", "야구, 축구, NBA·농구, 배구, 골프, 배드민턴 등 경기 하이라이트·분석 및 선수 기록·소식"),
    ("news", "🌍 시사·사건·미스터리", "뉴스, 정치, 국제정세, 밀리터리, 탐사보도, 범죄사건, 미스터리·괴담"),
    ("etc", "📌 기타·새 화제", "위 20개에 딱 맞지 않는 신규 밈이나 복합 화제"),
]

ALL_GENRE_KEYS = {g[0] for g in GENRES}
_GENRE_ENUM = [g[0] for g in GENRES]
_GENRE_GUIDE = "\n".join(f"- {k}: {label} — {desc}" for k, label, desc in GENRES)

# 구버전(30개 장르) DB 데이터 자동 매핑용
LEGACY_GENRE_MAP = {
    "sketch": "comedy", "camp": "travel", "home": "life", "inst": "music",
    "history": "science", "psych": "science", "book": "science",
    "job": "life", "craft": "life", "art": "life", "pet": "nature",
    "mystery": "news", "world": "news",
}

_YT_CAT_NAMES = {
    "1": "Film & Animation", "2": "Autos & Vehicles", "10": "Music",
    "15": "Pets & Animals", "17": "Sports", "19": "Travel & Events",
    "20": "Gaming", "22": "People & Blogs", "23": "Comedy",
    "24": "Entertainment", "25": "News & Politics", "26": "Howto & Style",
    "27": "Education", "28": "Science & Technology",
}

_SEED_SETS = [
    [
        ("웹예능 토크쇼", "variety"), ("스케치코미디 상황극", "comedy"), ("아이돌 자컨 컴백", "idol"),
        ("영화 리뷰 결말포함", "movie"), ("맛집 먹방 레시피", "food"), ("세계여행 캠핑 등산", "travel"),
        ("IT 가전 AI 리뷰", "tech"), ("주식 경제 부동산 전망", "economy"), ("과학 우주 역사 다큐", "science"),
        ("인테리어 복원 극한직업", "life"), ("강아지 고양이 야생동물", "nature"), ("시사 탐사보도 미스터리", "news"),
    ],
    [
        ("공연 무대 클래식 연주", "music"), ("애니메이션 웹툰 리뷰", "anime"), ("신작 게임 리뷰 e스포츠", "game"),
        ("자취 일상 브이로그", "vlog"), ("패션 코디 메이크업 뷰티", "fashion"), ("자동차 시승기 전기차", "car"),
        ("심리학 독서 공부법", "science"), ("헬스 러닝 의사 건강정보", "health"), ("프로야구 축구 NBA 하이라이트", "sports"),
        ("식물 가드닝 물생활 귀농", "nature"), ("밀리터리 국제정세 사건", "news"), ("드라마 리뷰 넷플릭스", "movie"),
    ],
]

_now_utc = datetime.now(timezone.utc)
_slot = (_now_utc.timetuple().tm_yday * 4 + _now_utc.hour // 6) % len(_SEED_SETS)
SEARCH_SEEDS = _SEED_SETS[_slot]

FOREIGN_SPORTS_RE = re.compile(
    r"\b(nba|nfl|mlb|nhl|ufc|epl|premier league|champions league|"
    r"laliga|la liga|serie a|bundesliga|ligue 1|espn|sky sports|f1|formula 1)\b",
    re.IGNORECASE,
)

_NON_HISTORY_RE = re.compile(r"(새\s*역사|역사상|역사적|역사를\s*쓰|역사를\s*새로|역대급)")
_TALK_LIVE_RE = re.compile(r"(\[라이브\]|특집\s*라이브|토크\s*라이브|소통\s*라이브|라방|생방송)")

_TOPIC_FALLBACK = {
    "Sport": ("sports", 8.0), "Basketball": ("sports", 9.0), "Baseball": ("sports", 9.0),
    "Association_football": ("sports", 9.0), "Video_game_culture": ("game", 8.0),
    "Action_game": ("game", 8.0), "Role-playing_video_game": ("game", 8.0),
    "Vehicle": ("car", 7.5), "Pets": ("nature", 7.5), "Technology": ("tech", 6.5),
    "Food": ("food", 6.0), "Tourism": ("travel", 6.0), "Fashion": ("fashion", 6.5),
    "Beauty": ("fashion", 6.5), "Health": ("health", 6.5), "Physical_fitness": ("health", 7.0),
    "Politics": ("news", 6.5), "Military": ("news", 7.0), "Business": ("economy", 6.0),
    "Classical_music": ("music", 7.5), "Jazz": ("music", 7.5), "Music": ("music", 5.5),
    "Pop_music": ("music", 5.0), "Film": ("movie", 5.5), "Humour": ("comedy", 5.0),
}

_CAT_FALLBACK_PRIOR = {
    "1": ("movie", 3.0), "2": ("car", 6.5), "10": ("music", 5.5),
    "15": ("nature", 6.5), "17": ("sports", 8.0), "19": ("travel", 4.5),
    "20": ("game", 8.0), "23": ("comedy", 4.5), "24": ("variety", 2.5),
    "25": ("news", 6.0), "28": ("tech", 3.0),
}

_FALLBACK_KW = {
    "economy": ["주식", "증권", "금융", "코스피", "나스닥", "삼전", "하이닉스", "부동산", "금리", "환율", "재테크", "비트코인"],
    "sports": ["프로야구", "kbo", "nba", "mlb", "epl", "손흥민", "이강인", "김민재", "오타니", "이정후", "국가대표", "k리그", "v리그", "득점", "어시", "홈런", "결승골", "농구", "축구", "야구", "하이라이트"],
    "game": ["게임", "롤토체스", "발로란트", "마인크래프트", "메이플", "로스트아크", "페이커", "e스포츠", "스팀게임", "닌텐도"],
    "idol": ["아이돌", "직캠", "컴백", "자컨", "안무연습", "뮤직뱅크", "인기가요", "쇼케이스"],
    "music": ["뮤직비디오", "official mv", "official video", "플레이리스트", "노래모음", "커버곡", "라이브클립", "밴드라이브", "콘서트", "피아노", "클래식", "오케스트라", "바이올린", "임윤찬", "조성진"],
    "comedy": ["스케치코미디", "상황극", "콩트", "개그", "코미디", "몰래카메라"],
    "variety": ["웹예능", "토크쇼", "핑계고", "살롱드립", "짠한형", "유퀴즈", "런닝맨", "나는솔로", "채널십오야", "예능"],
    "movie": ["영화리뷰", "결말포함", "드라마리뷰", "넷플릭스", "티빙", "예고편", "웹드라마"],
    "anime": ["애니메이션", "애니리뷰", "웹툰", "만화리뷰", "성우", "지브리", "버튜버"],
    "travel": ["여행", "캠핑", "차박", "등산", "한라산", "낚시", "백패킹", "호캉스"],
    "food": ["먹방", "레시피", "맛집", "요리", "위스키", "전통주", "하이볼", "베이킹", "편의점신상"],
    "fashion": ["패션", "코디", "룩북", "메이크업", "화장품", "올리브영", "스킨케어", "의류", "향수"],
    "tech": ["언박싱", "갤럭시", "아이폰", "맥북", "노트북", "인공지능", "챗지피티", "코딩", "개발자", "가전"],
    "car": ["자동차", "시승기", "전기차", "중고차", "바이크", "오토바이", "철도", "기차", "블랙박스"],
    "science": ["과학", "우주", "물리학", "천문학", "세계사", "한국사", "역사다큐", "심리학", "뇌과학", "철학", "책리뷰", "영어공부"],
    "life": ["인테리어", "건축", "집들이", "리모델링", "복원", "목공", "공예", "극한직업", "공장", "그림그리기", "사진"],
    "nature": ["강아지", "고양이", "반려견", "야생동물", "식물", "가드닝", "어항", "물생활", "귀농", "농사"],
    "health": ["헬스", "러닝", "마라톤", "다이어트", "필라테스", "의학", "건강정보", "영양제", "의사"],
    "news": ["뉴스", "속보", "시사", "탐사보도", "밀리터리", "국회", "국제정세", "미스터리", "괴담", "범죄사건", "미제사건"],
    "vlog": ["브이로그", "vlog", "모닝루틴", "자취일상"],
}

_RESPONSE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "STRING"},
            "g": {"type": "STRING", "enum": _GENRE_ENUM},
            "tp": {"type": "STRING"},
        },
        "required": ["id", "g", "tp"],
    },
}


def normalize_genre(g: Optional[str]) -> str:
    if not g:
        return "etc"
    if g in ALL_GENRE_KEYS:
        return g
    return LEGACY_GENRE_MAP.get(g, "etc")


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


def classify_genre_rule(snippet: Dict, topic_urls: Optional[List[str]] = None, dur_sec: int = 0) -> str:
    cat_id = str(snippet.get("categoryId", "0"))
    raw_title = (snippet.get("title") or "").lower()
    clean_title = _NON_HISTORY_RE.sub("", raw_title)
    channel = (snippet.get("channelTitle") or "").lower()

    if channel.endswith(" - topic") and cat_id == "10":
        return "music"

    scores: Dict[str, float] = {}

    if cat_id in _CAT_FALLBACK_PRIOR:
        g, pts = _CAT_FALLBACK_PRIOR[cat_id]
        scores[g] = scores.get(g, 0.0) + pts

    for url in (topic_urls or []):
        slug = str(url).rsplit("/", 1)[-1]
        if slug in _TOPIC_FALLBACK:
            g, pts = _TOPIC_FALLBACK[slug]
            scores[g] = scores.get(g, 0.0) + pts

    for g_key, kws in _FALLBACK_KW.items():
        pts = sum(6.0 for kw in kws if kw in clean_title) + sum(3.0 for kw in kws if kw in channel)
        if pts > 0:
            scores[g_key] = scores.get(g_key, 0.0) + pts

    if cat_id != "10" and _TALK_LIVE_RE.search(raw_title) and dur_sec >= 1200:
        scores["variety"] = scores.get("variety", 0.0) + 7.0

    if scores:
        best_g, best_s = max(scores.items(), key=lambda x: x[1])
        if best_s >= 4.5:
            return best_g
    return "etc"


def _fmt_min(sec: int) -> str:
    return f"{max(1, round(sec / 60))}분" if sec >= 60 else f"{sec}초"


def _call_gemini_batch(api_key: str, batch: List[Dict]) -> Tuple[Optional[List[Dict]], str]:
    items_payload = [
        {
            "id": x["id"],
            "title": x["title"][:95],
            "ch": x["ch"][:40],
            "dur": _fmt_min(x.get("dur", 0)),
            "yt_cat": _YT_CAT_NAMES.get(str(x.get("cat", "0")), "Unknown"),
            "yt_topics": [u.rsplit("/", 1)[-1] for u in x.get("topics", [])[:4]],
            "tags": [str(t)[:20] for t in x.get("tags", [])[:6]],
            "desc": re.sub(r"https?://\S+", "", x.get("desc", ""))[:130].replace("\n", " "),
            "ch_hist": x.get("ch_hist", ""),
        }
        for x in batch
    ]

    prompt = (
        "너는 한국 유튜브 트렌드 영상의 의미를 정밀 분류하는 AI 분류기다.\n"
        "아래 영상 목록의 제목·채널·영상길이(dur)·YouTube 공식카테고리(yt_cat)·토픽·설명을 종합해 "
        "각 영상의 핵심 카테고리 코드(g) 1개와 핵심 화제 주제(tp)를 JSON 배열로 반환하라.\n\n"
        "[카테고리 목록]\n"
        f"{_GENRE_GUIDE}\n\n"
        "[핵심 판별 원칙]\n"
        "1. 단어 일치가 아니라 영상의 '실제 주제'로 판단하라. (예: '매경기가 새역사인 쿠퍼 플래그 NBA'는 스포츠 기록이므로 sports, 먹방 유튜버의 등산 영상은 travel)\n"
        "2. 'music'은 노래·음원·콘서트·무대 공연·악기 연주에만 사용하라. 연예인·스트리머·예능 채널의 일반 토크 생방송([라이브], 라방, 1~2시간 방송 등)은 반드시 variety(또는 내용에 맞는 news/game 등)로 분류하라.\n"
        "3. 신인 아이돌, 신작 게임, 새로 뜬 인물·사건도 문맥과 채널 특성(ch_hist 포함)으로 정확히 분류하라.\n"
        "4. tp는 현재 화제가 되는 구체적 고유명사·작품·사건·이슈명(2~10자 한국어, 예: '쿠퍼플래그', '흑백요리사2', '임윤찬')일 때만 작성하고, 평범한 일상이면 빈 문자열(\"\")로 두라.\n\n"
        f"[영상 목록]\n{json.dumps(items_payload, ensure_ascii=False)}"
    )

    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    models = ("gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash")

    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for use_schema in (True, False):
            gen_cfg: Dict = {"temperature": 0.1, "responseMimeType": "application/json"}
            if use_schema:
                gen_cfg["responseSchema"] = _RESPONSE_SCHEMA
            body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg}
            try:
                res = requests.post(url, headers=headers, json=body, timeout=40)
                if res.status_code == 404:
                    print(f"[AI 안내] {model} 미지원(404), 다음 모델 시도")
                    break
                if res.status_code == 400 and use_schema:
                    continue
                if res.status_code == 429:
                    print(f"[AI 경고] {model} 속도 제한(429), 3초 대기 후 재시도")
                    time.sleep(3.0)
                    res = requests.post(url, headers=headers, json=body, timeout=40)
                if res.status_code != 200:
                    print(f"[AI 오류] {model} HTTP {res.status_code}: {res.text[:200]}")
                    break
                data = res.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    return parsed, model
            except Exception as e:
                print(f"[AI 오류] {model} 예외: {e}")
                break

    return None, ""


def classify_batch_with_gemini(items: List[Dict], batch_size: int = 25, max_batches: int = 16) -> Dict[str, Tuple[str, str]]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("[AI 경고] GEMINI_API_KEY 환경 변수가 비어 있어 규칙 기반 폴백만 실행됩니다.")
        return {}
    if not items:
        return {}

    results: Dict[str, Tuple[str, str]] = {}
    targets = items[: batch_size * max_batches]
    used_model = ""

    for i in range(0, len(targets), batch_size):
        batch = targets[i : i + batch_size]
        parsed, model = _call_gemini_batch(api_key, batch)
        if not parsed:
            print(f"[AI 중단] 배치 {i // batch_size + 1} 실패로 나머지 배치를 중단합니다.")
            break
        used_model = model or used_model
        for row in parsed:
            if not isinstance(row, dict):
                continue
            vid = str(row.get("id", "")).strip()
            if not vid:
                continue
            g = normalize_genre(str(row.get("g", "etc")).strip())
            tp = re.sub(r"^[#\s]+", "", str(row.get("tp", "")).strip())[:14]
            results[vid] = (g, tp)
        if i + batch_size < len(targets):
            time.sleep(1.0)

    if results:
        print(f"[AI] Gemini({used_model}) 자동 분류 완료: {len(results)}/{len(targets)}건")
    return results
