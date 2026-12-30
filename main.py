import html
import math
import os
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import requests

# ==========================================================
# 사용자 맞춤 설정 (원하는 대로 숫자를 바꿔서 쓸 수 있습니다)
# ==========================================================
KOREAN_ONLY = True                # True: 한국어 영상만 수집/노출 (해외 영어 영상 자동 제외)
EXCLUDE_CATEGORIES_FROM_ALL = {"17"}  # 종합 탭에서 제외할 카테고리 ("17": 스포츠). 포함하려면 set()
MAX_PER_CATEGORY_IN_ALL = 2       # 종합 탭에서 같은 분야(음악/게임/예능 등) 최대 노출 수
MAX_PER_SOURCE_IN_ALL = 1         # 종합 탭에서 같은 급상승 키워드(주제) 최대 노출 수
MAX_PER_CHANNEL = 1               # 한 탭 안에서 같은 채널 최대 노출 수
# ==========================================================

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
DB_PATH = "youtube_trending.db"
OUTPUT_HTML = "docs/index.html"
BASE_URL = "https://www.googleapis.com/youtube/v3"
KST = timezone(timedelta(hours=9))

# 유튜브 공식 categoryId -> 한국어 카테고리명 매핑
CATEGORY_NAMES = {
    "1": "영화·애니",
    "2": "자동차",
    "10": "음악",
    "15": "동물",
    "17": "스포츠",
    "19": "여행",
    "20": "게임",
    "22": "인물·블로그",
    "23": "코미디",
    "24": "엔터·예능",
    "25": "뉴스·이슈",
    "26": "노하우·스타일",
    "27": "교육·지식",
    "28": "과학·IT",
}

# 옛날 인급동 스타일 세부 탭 구성
TAB_CATEGORY_GROUPS = {
    "music": {"10"},
    "gaming": {"20"},
    "ent": {"1", "23", "24"},
    "life": {"2", "15", "19", "22", "26", "27", "28"},
    "news": {"25"},
}


def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            video_id TEXT PRIMARY KEY,
            title TEXT,
            channel_title TEXT,
            thumbnail TEXT,
            published_at TEXT,
            duration_sec INTEGER,
            source TEXT,
            first_seen_at TEXT,
            category_id TEXT DEFAULT '0',
            is_korean INTEGER DEFAULT 1
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT,
            captured_at TEXT,
            views INTEGER,
            likes INTEGER,
            comments INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS external_mentions (
            video_id TEXT PRIMARY KEY,
            mention_count INTEGER DEFAULT 0,
            updated_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS rank_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT,
            tab TEXT,
            video_id TEXT,
            rank INTEGER
        )
    """)

    # 기존 DB 자동 업그레이드 (이전 버전에서 만든 DB와 충돌 방지)
    existing_cols = {row[1] for row in cur.execute("PRAGMA table_info(videos)").fetchall()}
    if "category_id" not in existing_cols:
        cur.execute("ALTER TABLE videos ADD COLUMN category_id TEXT DEFAULT '0'")
    if "is_korean" not in existing_cols:
        cur.execute("ALTER TABLE videos ADD COLUMN is_korean INTEGER DEFAULT 1")

    cur.execute("CREATE INDEX IF NOT EXISTS idx_snap_vid_time ON snapshots(video_id, captured_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_rank_tab_run ON rank_history(tab, run_at)")
    conn.commit()
    return conn


def prune_old_data(conn: sqlite3.Connection, keep_days: int = 10) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
    cur = conn.cursor()
    cur.execute("DELETE FROM snapshots WHERE captured_at < ?", (cutoff,))
    cur.execute("DELETE FROM videos WHERE first_seen_at < ?", (cutoff,))
    cur.execute("DELETE FROM external_mentions WHERE updated_at < ?", (cutoff,))
    cur.execute("DELETE FROM rank_history WHERE run_at < ?", (cutoff,))
    conn.commit()
    cur.execute("VACUUM")


def parse_iso8601_duration(duration: str) -> int:
    match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not match:
        return 0
    h = int(match.group(1) or 0)
    m = int(match.group(2) or 0)
    s = int(match.group(3) or 0)
    return h * 3600 + m * 60 + s


def is_korean_video(snippet: Dict) -> bool:
    """한국 시청자 대상 영상인지 판별 (해외 영어 스포츠·해외 채널 차단)"""
    audio_lang = (snippet.get("defaultAudioLanguage") or "").lower()
    default_lang = (snippet.get("defaultLanguage") or "").lower()
    if audio_lang.startswith("ko") or default_lang.startswith("ko"):
        return True

    title = snippet.get("title", "")
    channel = snippet.get("channelTitle", "")
    desc = snippet.get("description", "")

    # 제목이나 채널명에 한글이 포함된 경우
    if re.search(r"[가-힣]", title) or re.search(r"[가-힣]", channel):
        return True

    # K-POP MV처럼 영문 제목이지만 한국어 설명이 충분히 포함된 경우
    if len(re.findall(r"[가-힣]", desc)) >= 8:
        return True

    return False


def fetch_google_trends_kr(limit: int = 10) -> List[str]:
    url = "https://trends.google.co.kr/trending/rss?geo=KR"
    try:
        res = requests.get(url, timeout=15)
        res.raise_for_status()
        root = ET.fromstring(res.content)
        keywords = [
            item.find("title").text.strip()
            for item in root.findall(".//item")
            if item.find("title") is not None and item.find("title").text
        ]
        return keywords[:limit]
    except Exception as e:
        print(f"[경고] Google Trends 수집 실패: {e}")
        return []


def collect_candidate_video_ids(lookback_hours: int = 72) -> Tuple[Dict[str, str], List[str]]:
    candidates: Dict[str, str] = {}

    # 1) YouTube 한국 mostPopular 차트 (호출당 1유닛)
    pop_res = requests.get(
        f"{BASE_URL}/videos",
        params={
            "part": "id",
            "chart": "mostPopular",
            "regionCode": "KR",
            "maxResults": 50,
            "key": YOUTUBE_API_KEY,
        },
        timeout=15,
    ).json()

    if "error" in pop_res:
        raise RuntimeError(f"YouTube API 오류(mostPopular): {pop_res['error']}")

    for item in pop_res.get("items", []):
        candidates[item["id"]] = "인기차트"

    # 2) Google Trends 한국 급상승 키워드 기반 최근 영상 검색
    published_after = (
        datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    trend_keywords = fetch_google_trends_kr(limit=10)
    for kw in trend_keywords:
        search_res = requests.get(
            f"{BASE_URL}/search",
            params={
                "part": "id",
                "q": kw,
                "type": "video",
                "regionCode": "KR",
                "relevanceLanguage": "ko",
                "order": "viewCount",
                "publishedAfter": published_after,
                "maxResults": 10,
                "key": YOUTUBE_API_KEY,
            },
            timeout=15,
        ).json()

        if "error" in search_res:
            print(f"[경고] search.list 오류({kw}): {search_res['error'].get('message')}")
            break

        for item in search_res.get("items", []):
            vid = item.get("id", {}).get("videoId")
            if vid and vid not in candidates:
                candidates[vid] = f"#{kw}"

    return candidates, trend_keywords


def fetch_and_store_snapshots(conn: sqlite3.Connection, candidates: Dict[str, str]) -> int:
    cur = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()

    existing_ids = {
        row[0]
        for row in cur.execute("SELECT video_id FROM videos WHERE first_seen_at >= ?", (cutoff,))
    }
    all_ids = list(set(candidates.keys()) | existing_ids)
    stored_count = 0

    for i in range(0, len(all_ids), 50):
        batch = all_ids[i : i + 50]
        res = requests.get(
            f"{BASE_URL}/videos",
            params={
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(batch),
                "key": YOUTUBE_API_KEY,
            },
            timeout=15,
        ).json()

        if "error" in res:
            print(f"[경고] videos.list 배치 오류: {res['error'].get('message')}")
            continue

        for item in res.get("items", []):
            vid = item["id"]
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            details = item.get("contentDetails", {})
            thumbs = snippet.get("thumbnails", {})
            thumb_url = (
                thumbs.get("high", {}).get("url")
                or thumbs.get("medium", {}).get("url")
                or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            )

            duration_sec = parse_iso8601_duration(details.get("duration", ""))
            source = candidates.get(vid, "추적중")
            category_id = str(snippet.get("categoryId", "0"))
            kr_flag = 1 if is_korean_video(snippet) else 0

            # 기존 영상도 category_id와 is_korean 정보를 최신화
            cur.execute(
                """
                INSERT INTO videos
                (video_id, title, channel_title, thumbnail, published_at, duration_sec, source, first_seen_at, category_id, is_korean)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET
                    title = excluded.title,
                    channel_title = excluded.channel_title,
                    thumbnail = excluded.thumbnail,
                    duration_sec = excluded.duration_sec,
                    category_id = excluded.category_id,
                    is_korean = excluded.is_korean
                """,
                (
                    vid,
                    snippet.get("title", ""),
                    snippet.get("channelTitle", ""),
                    thumb_url,
                    snippet.get("publishedAt", now_iso),
                    duration_sec,
                    source,
                    now_iso,
                    category_id,
                    kr_flag,
                ),
            )
            cur.execute(
                """
                INSERT INTO snapshots (video_id, captured_at, views, likes, comments)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    vid,
                    now_iso,
                    int(stats.get("viewCount", 0)),
                    int(stats.get("likeCount", 0)),
                    int(stats.get("commentCount", 0)),
                ),
            )
            stored_count += 1

    conn.commit()
    return stored_count


def score_all_videos(
    conn: sqlite3.Connection,
    min_views: int = 5000,
    half_life_hours: float = 36.0,
) -> List[Dict]:
    cur = conn.cursor()
    now = datetime.now(timezone.utc)
    scored: List[Dict] = []

    videos = cur.execute(
        """
        SELECT video_id, title, channel_title, thumbnail, published_at,
               duration_sec, source, category_id, is_korean
        FROM videos
        """
    ).fetchall()

    for vid, title, channel, thumbnail, pub_str, duration_sec, source, cat_id, kr_flag in videos:
        if duration_sec == 0:
            continue
        if KOREAN_ONLY and kr_flag == 0:
            continue

        snaps = cur.execute(
            """
            SELECT captured_at, views, likes, comments
            FROM snapshots
            WHERE video_id = ?
            ORDER BY captured_at DESC
            LIMIT 2
            """,
            (vid,),
        ).fetchall()

        if not snaps:
            continue

        latest_time_str, views, likes, comments = snaps[0]
        if views < min_views:
            continue

        pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
        latest_dt = datetime.fromisoformat(latest_time_str)
        age_hours = max((now - pub_dt).total_seconds() / 3600.0, 0.5)

        if age_hours > 168:  # 7일 초과 제외
            continue

        avg_vel = views / age_hours
        has_delta = False

        if len(snaps) == 2:
            prev_time_str, prev_views, _, _ = snaps[1]
            prev_dt = datetime.fromisoformat(prev_time_str)
            delta_hours = (latest_dt - prev_dt).total_seconds() / 3600.0
            if delta_hours >= 0.2:
                delta_views = max(views - prev_views, 0)
                v_vel = delta_views / delta_hours
                breakout_ratio = v_vel / (avg_vel + 100.0)
                has_delta = True
            else:
                v_vel = avg_vel
                breakout_ratio = 1.0
        else:
            v_vel = avg_vel
            breakout_ratio = 1.0

        e_rate = (likes + 3 * comments) / (views + 100.0)
        mention_row = cur.execute(
            "SELECT mention_count FROM external_mentions WHERE video_id = ?", (vid,)
        ).fetchone()
        m_ext = mention_row[0] if mention_row else 0

        raw_score = (
            1.0 * math.log1p(v_vel)
            + 2.5 * math.log1p(breakout_ratio)
            + 0.4 * (e_rate * 100.0)
            + 1.5 * math.log1p(m_ext)
        )
        time_decay = 1.0 + (age_hours / half_life_hours) ** 1.2
        final_score = raw_score / time_decay

        is_shorts = duration_sec <= 180
        cat_id_str = str(cat_id or "0")

        scored.append(
            {
                "score": round(final_score, 2),
                "video_id": vid,
                "is_shorts": is_shorts,
                "title": title,
                "channel": channel,
                "thumbnail": thumbnail,
                "views": views,
                "v_vel_per_hr": int(v_vel),
                "breakout": round(breakout_ratio, 2),
                "has_delta": has_delta,
                "age_hours": age_hours,
                "duration_sec": duration_sec,
                "source": source,
                "category_id": cat_id_str,
                "category_name": CATEGORY_NAMES.get(cat_id_str, "기타"),
            }
        )

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored


def select_diverse_videos(
    items: List[Dict],
    limit: int = 20,
    max_per_category: Optional[int] = None,
    max_per_source: Optional[int] = None,
    max_per_channel: int = MAX_PER_CHANNEL,
) -> List[Dict]:
    """분야·키워드(주제)·채널 중복을 제한해 골고루 선별"""
    selected: List[Dict] = []
    cat_counts: Counter = Counter()
    src_counts: Counter = Counter()
    ch_counts: Counter = Counter()

    for item in items:
        ch = item["channel"]
        cat = item["category_id"]
        src = item["source"]

        if max_per_channel and ch_counts[ch] >= max_per_channel:
            continue
        if max_per_category and cat_counts[cat] >= max_per_category:
            continue
        if max_per_source and src.startswith("#") and src_counts[src] >= max_per_source:
            continue

        selected.append(dict(item))
        ch_counts[ch] += 1
        cat_counts[cat] += 1
        if src.startswith("#"):
            src_counts[src] += 1

        if len(selected) >= limit:
            break

    return selected


def apply_and_save_rank_changes(
    conn: sqlite3.Connection, tab: str, items: List[Dict], run_at: str
) -> List[Dict]:
    """직전 실행 순위와 비교해 NEW / ▲ / ▼ 변동 배지 계산 후 저장"""
    cur = conn.cursor()
    last_run_row = cur.execute(
        "SELECT MAX(run_at) FROM rank_history WHERE tab = ?", (tab,)
    ).fetchone()
    last_run_at = last_run_row[0] if last_run_row else None

    prev_ranks: Dict[str, int] = {}
    if last_run_at:
        for vid, rnk in cur.execute(
            "SELECT video_id, rank FROM rank_history WHERE tab = ? AND run_at = ?",
            (tab, last_run_at),
        ).fetchall():
            prev_ranks[vid] = rnk

    for idx, item in enumerate(items, 1):
        vid = item["video_id"]
        if not prev_ranks:
            item["rank_change"] = None  # 최초 실행 시 비교 대상 없음
        elif vid not in prev_ranks:
            item["rank_change"] = "NEW"
        else:
            diff = prev_ranks[vid] - idx
            if diff > 0:
                item["rank_change"] = f"UP:{diff}"
            elif diff < 0:
                item["rank_change"] = f"DOWN:{abs(diff)}"
            else:
                item["rank_change"] = "SAME"

        cur.execute(
            "INSERT INTO rank_history (run_at, tab, video_id, rank) VALUES (?, ?, ?, ?)",
            (run_at, tab, vid, idx),
        )

    conn.commit()
    return items


def format_kr_number(n: int) -> str:
    if n >= 100_000_000:
        return f"{n / 100_000_000:.1f}억".replace(".0억", "억")
    if n >= 10_000:
        val = f"{n / 10_000:.1f}"
        return f"{val[:-2] if val.endswith('.0') else val}만"
    return f"{n:,}"


def format_duration(sec: int) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_age(hours: float) -> str:
    if hours < 1:
        return f"{max(int(hours * 60), 1)}분 전"
    if hours < 24:
        return f"{int(hours)}시간 전"
    return f"{int(hours // 24)}일 전"


def render_rank_change_badge(rc: Optional[str]) -> str:
    if not rc:
        return ""
    if rc == "NEW":
        return '<span class="rc rc-new">NEW</span>'
    if rc.startswith("UP:"):
        return f'<span class="rc rc-up">▲ {rc.split(":")[1]}</span>'
    if rc.startswith("DOWN:"):
        return f'<span class="rc rc-down">▼ {rc.split(":")[1]}</span>'
    return '<span class="rc rc-same">-</span>'


def render_cards(items: List[Dict]) -> str:
    if not items:
        return '<div class="empty">해당 분야에 집계된 한국어 급상승 영상이 아직 없습니다.</div>'

    cards = []
    for idx, item in enumerate(items, 1):
        rank_cls = f"rank top-{idx}" if idx <= 3 else "rank"
        vel_label = "시간당" if item["has_delta"] else "평균 시간당"
        vel_text = f"🔥 {vel_label} +{format_kr_number(item['v_vel_per_hr'])}회"
        is_shorts_js = "true" if item["is_shorts"] else "false"
        fallback_url = (
            f"https://www.youtube.com/shorts/{item['video_id']}"
            if item["is_shorts"]
            else f"https://www.youtube.com/watch?v={item['video_id']}"
        )

        badges = [
            f'<span class="pill cat">{html.escape(item["category_name"])}</span>',
            f'<span class="pill vel">{vel_text}</span>',
        ]
        if item["has_delta"] and item["breakout"] >= 1.5:
            badges.append(f'<span class="pill boost">🚀 {item["breakout"]}x 급등</span>')
        if item["source"].startswith("#"):
            badges.append(f'<span class="pill tag">{html.escape(item["source"])}</span>')

        rc_badge = render_rank_change_badge(item.get("rank_change"))
        safe_ch = html.escape(item["channel"], quote=True)
        safe_src = html.escape(item["source"], quote=True)

        card_html = f"""
        <article class="card" data-channel="{safe_ch}" data-source="{safe_src}">
          <a class="card-link" href="{fallback_url}" target="_blank" rel="noopener noreferrer"
             onclick="return openYouTube(event, '{item['video_id']}', {is_shorts_js})">
            <div class="thumb-wrap">
              <img src="{html.escape(item['thumbnail'])}" alt="" loading="lazy" />
              <div class="rank-group">
                <span class="{rank_cls}">{idx}</span>
                {rc_badge}
              </div>
              <span class="duration">{format_duration(item['duration_sec'])}</span>
            </div>
            <div class="info">
              <h2 class="title">{html.escape(item['title'])}</h2>
              <div class="meta">
                <span class="channel">{html.escape(item['channel'])}</span>
                <span>· 조회수 {format_kr_number(item['views'])}회 · {format_age(item['age_hours'])}</span>
              </div>
              <div class="badges">{''.join(badges)}</div>
            </div>
          </a>
          <div class="card-footer">
            <button type="button" class="hide-btn" data-channel="{safe_ch}" onclick="hideChannel(this)">
              ✕ 이 채널 숨기기
            </button>
          </div>
        </article>
        """
       
