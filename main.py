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

# 사용자 맞춤 설정
EXCLUDE_FOREIGN_SPORTS = True
MAX_PER_CATEGORY_IN_ALL = 4
MAX_PER_SOURCE_IN_ALL = 3
MAX_PER_CHANNEL = 2

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
DB_PATH = "youtube_trending.db"
TEMPLATE_HTML = "template.html"
OUTPUT_HTML = "docs/index.html"
BASE_URL = "https://www.googleapis.com/youtube/v3"
KST = timezone(timedelta(hours=9))

CATEGORY_NAMES = {
    "1": "영화·애니", "2": "자동차", "10": "음악", "15": "동물",
    "17": "스포츠", "19": "여행", "20": "게임", "22": "인물·블로그",
    "23": "코미디", "24": "엔터·예능", "25": "뉴스·이슈",
    "26": "노하우·스타일", "27": "교육·지식", "28": "과학·IT",
}

CATEGORY_GROUPS = [
    ("music", "🎵 음악", {"10"}),
    ("gaming", "🎮 게임", {"20"}),
    ("ent", "🎬 예능·영화", {"1", "23", "24"}),
    ("life", "💡 일상·지식", {"2", "15", "19", "22", "26", "27", "28"}),
    ("news", "📰 뉴스·이슈", {"25"}),
    ("sports", "⚽ 국내 스포츠", {"17"}),
]

FOREIGN_SPORTS_PATTERN = re.compile(
    r"\b(nba|nfl|mlb|nhl|ufc|epl|premier league|champions league|"
    r"laliga|la liga|serie a|bundesliga|ligue 1|espn|sky sports|f1|formula 1)\b",
    re.IGNORECASE,
)


def map_category_group(category_id: str) -> str:
    for key, _, id_set in CATEGORY_GROUPS:
        if category_id in id_set:
            return key
    return "life"


def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            video_id TEXT PRIMARY KEY, title TEXT, channel_title TEXT,
            thumbnail TEXT, published_at TEXT, duration_sec INTEGER,
            source TEXT, first_seen_at TEXT,
            category_id TEXT DEFAULT '0', is_korean INTEGER DEFAULT 1
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT,
            captured_at TEXT, views INTEGER, likes INTEGER, comments INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS external_mentions (
            video_id TEXT PRIMARY KEY, mention_count INTEGER DEFAULT 0, updated_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS rank_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT,
            tab TEXT, video_id TEXT, rank INTEGER
        )
    """)
    cols = {row[1] for row in cur.execute("PRAGMA table_info(videos)").fetchall()}
    if "category_id" not in cols:
        cur.execute("ALTER TABLE videos ADD COLUMN category_id TEXT DEFAULT '0'")
    if "is_korean" not in cols:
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
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def is_korean_video(snippet: Dict) -> bool:
    audio_lang = (snippet.get("defaultAudioLanguage") or "").lower()
    default_lang = (snippet.get("defaultLanguage") or "").lower()
    if audio_lang.startswith("ko") or default_lang.startswith("ko"):
        return True
    if re.search(r"[가-힣]", snippet.get("title", "")) or re.search(r"[가-힣]", snippet.get("channelTitle", "")):
        return True
    return len(re.findall(r"[가-힣]", snippet.get("description", ""))) >= 8


def is_foreign_sports(cat_id: str, kr_flag: int, title: str, channel: str) -> bool:
    if kr_flag == 1:
        return False
    return cat_id == "17" or bool(FOREIGN_SPORTS_PATTERN.search(f"{title} {channel}"))


def fetch_google_trends_kr(limit: int = 10) -> List[str]:
    try:
        res = requests.get("https://trends.google.co.kr/trending/rss?geo=KR", timeout=15)
        res.raise_for_status()
        root = ET.fromstring(res.content)
        return [
            item.find("title").text.strip()
            for item in root.findall(".//item")
            if item.find("title") is not None and item.find("title").text
        ][:limit]
    except Exception as e:
        print(f"[경고] Google Trends 수집 실패: {e}")
        return []


def collect_candidate_video_ids(lookback_hours: int = 72) -> Tuple[Dict[str, str], List[str]]:
    candidates: Dict[str, str] = {}
    pop_res = requests.get(
        f"{BASE_URL}/videos",
        params={"part": "id", "chart": "mostPopular", "regionCode": "KR", "maxResults": 50, "key": YOUTUBE_API_KEY},
        timeout=15,
    ).json()
    if "error" in pop_res:
        raise RuntimeError(f"YouTube API 오류(mostPopular): {pop_res['error']}")
    for item in pop_res.get("items", []):
        candidates[item["id"]] = "인기차트"

    published_after = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    trend_keywords = fetch_google_trends_kr(limit=10)
    for kw in trend_keywords:
        search_res = requests.get(
            f"{BASE_URL}/search",
            params={
                "part": "id", "q": kw, "type": "video", "regionCode": "KR",
                "relevanceLanguage": "ko", "order": "viewCount",
                "publishedAfter": published_after, "maxResults": 10, "key": YOUTUBE_API_KEY,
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
    existing_ids = {row[0] for row in cur.execute("SELECT video_id FROM videos WHERE first_seen_at >= ?", (cutoff,))}
    all_ids = list(set(candidates.keys()) | existing_ids)
    stored_count = 0

    for i in range(0, len(all_ids), 50):
        batch = all_ids[i : i + 50]
        res = requests.get(
            f"{BASE_URL}/videos",
            params={"part": "snippet,statistics,contentDetails", "id": ",".join(batch), "key": YOUTUBE_API_KEY},
            timeout=15,
        ).json()
        if "error" in res:
            print(f"[경고] videos.list 오류: {res['error'].get('message')}")
            continue
        for item in res.get("items", []):
            vid = item["id"]
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            thumbs = snippet.get("thumbnails", {})
            thumb_url = (
                thumbs.get("high", {}).get("url")
                or thumbs.get("medium", {}).get("url")
                or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            )
            duration_sec = parse_iso8601_duration(item.get("contentDetails", {}).get("duration", ""))
            cur.execute(
                """
                INSERT INTO videos
                (video_id, title, channel_title, thumbnail, published_at, duration_sec, source, first_seen_at, category_id, is_korean)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET
                    title=excluded.title, channel_title=excluded.channel_title,
                    thumbnail=excluded.thumbnail, duration_sec=excluded.duration_sec,
                    category_id=excluded.category_id, is_korean=excluded.is_korean
                """,
                (
                    vid, snippet.get("title", ""), snippet.get("channelTitle", ""),
                    thumb_url, snippet.get("publishedAt", now_iso), duration_sec,
                    candidates.get(vid, "추적중"), now_iso,
                    str(snippet.get("categoryId", "0")), 1 if is_korean_video(snippet) else 0,
                ),
            )
            cur.execute(
                "INSERT INTO snapshots (video_id, captured_at, views, likes, comments) VALUES (?, ?, ?, ?, ?)",
                (vid, now_iso, int(stats.get("viewCount", 0)), int(stats.get("likeCount", 0)), int(stats.get("commentCount", 0))),
            )
            stored_count += 1
    conn.commit()
    return stored_count


def score_all_videos(conn: sqlite3.Connection, min_views: int = 5000, half_life_hours: float = 36.0) -> List[Dict]:
    cur = conn.cursor()
    now = datetime.now(timezone.utc)
    scored: List[Dict] = []

    rows = cur.execute(
        "SELECT video_id, title, channel_title, thumbnail, published_at, duration_sec, source, category_id, is_korean FROM videos"
    ).fetchall()

    for vid, title, channel, thumbnail, pub_str, duration_sec, source, cat_id, kr_flag in rows:
        if duration_sec == 0:
            continue
        cat_id_str = str(cat_id or "0")
        if EXCLUDE_FOREIGN_SPORTS and is_foreign_sports(cat_id_str, kr_flag, title, channel):
            continue
        snaps = cur.execute(
            "SELECT captured_at, views, likes, comments FROM snapshots WHERE video_id=? ORDER BY captured_at DESC LIMIT 2",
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
        if age_hours > 168:
            continue

        avg_vel = views / age_hours
        has_delta = False
        if len(snaps) == 2:
            prev_dt = datetime.fromisoformat(snaps[1][0])
            delta_hours = (latest_dt - prev_dt).total_seconds() / 3600.0
            if delta_hours >= 0.2:
                v_vel = max(views - snaps[1][1], 0) / delta_hours
                breakout_ratio = v_vel / (avg_vel + 100.0)
                has_delta = True
            else:
                v_vel, breakout_ratio = avg_vel, 1.0
        else:
            v_vel, breakout_ratio = avg_vel, 1.0

        e_rate = (likes + 3 * comments) / (views + 100.0)
        m_row = cur.execute("SELECT mention_count FROM external_mentions WHERE video_id=?", (vid,)).fetchone()
        m_ext = m_row[0] if m_row else 0
        raw_score = math.log1p(v_vel) + 2.5 * math.log1p(breakout_ratio) + 0.4 * (e_rate * 100.0) + 1.5 * math.log1p(m_ext)
        final_score = raw_score / (1.0 + (age_hours / half_life_hours) ** 1.2)

        scored.append({
            "score": round(final_score, 2), "video_id": vid, "is_shorts": duration_sec <= 180,
            "is_korean": kr_flag == 1, "title": title, "channel": channel, "thumbnail": thumbnail,
            "views": views, "v_vel_per_hr": int(v_vel), "breakout": round(breakout_ratio, 2),
            "has_delta": has_delta, "age_hours": age_hours, "duration_sec": duration_sec,
            "source": source, "category_id": cat_id_str,
            "category_name": CATEGORY_NAMES.get(cat_id_str, "기타"),
            "group_key": map_category_group(cat_id_str),
        })

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored


def select_diverse_videos(
    items: List[Dict], limit: int = 30,
    max_per_category: Optional[int] = None,
    max_per_source: Optional[int] = None,
    max_per_channel: int = MAX_PER_CHANNEL,
) -> List[Dict]:
    selected, cat_c, src_c, ch_c = [], Counter(), Counter(), Counter()
    for item in items:
        ch, cat, src = item["channel"], item["group_key"], item["source"]
        if max_per_channel and ch_c[ch] >= max_per_channel:
            continue
        if max_per_category and cat_c[cat] >= max_per_category:
            continue
        if max_per_source and src.startswith("#") and src_c[src] >= max_per_source:
            continue
        selected.append(dict(item))
        ch_c[ch] += 1
        cat_c[cat] += 1
        if src.startswith("#"):
            src_c[src] += 1
        if len(selected) >= limit:
            break
    return selected


def build_category_pool(long_scored: List[Dict], per_group_limit: int = 15) -> List[Dict]:
    merged: Dict[str, Dict] = {}
    for g_key, _, _ in CATEGORY_GROUPS:
        g_items = [v for v in long_scored if v["group_key"] == g_key]
        for item in select_diverse_videos(g_items, limit=per_group_limit, max_per_source=MAX_PER_SOURCE_IN_ALL, max_per_channel=MAX_PER_CHANNEL):
            merged[item["video_id"]] = item
    pool = list(merged.values())
    pool.sort(key=lambda x: x["score"], reverse=True)
    return pool


def apply_and_save_rank_changes(conn: sqlite3.Connection, tab: str, items: List[Dict], run_at: str) -> List[Dict]:
    cur = conn.cursor()
    row = cur.execute("SELECT MAX(run_at) FROM rank_history WHERE tab=?", (tab,)).fetchone()
    prev_ranks: Dict[str, int] = {}
    if row and row[0]:
        for vid, rnk in cur.execute("SELECT video_id, rank FROM rank_history WHERE tab=? AND run_at=?", (tab, row[0])).fetchall():
            prev_ranks[vid] = rnk
    for idx, item in enumerate(items, 1):
        vid = item["video_id"]
        if not prev_ranks:
            item["rank_change"] = None
        elif vid not in prev_ranks:
            item["rank_change"] = "NEW"
        else:
            diff = prev_ranks[vid] - idx
            item["rank_change"] = f"UP:{diff}" if diff > 0 else (f"DOWN:{abs(diff)}" if diff < 0 else "SAME")
        cur.execute("INSERT INTO rank_history (run_at, tab, video_id, rank) VALUES (?, ?, ?, ?)", (run_at, tab, vid, idx))
    conn.commit()
    return items


def format_kr(n: int) -> str:
    if n >= 100_000_000:
        return f"{n / 100_000_000:.1f}억".replace(".0억", "억")
    if n >= 10_000:
        val = f"{n / 10_000:.1f}"
        return f"{val[:-2] if val.endswith('.0') else val}만"
    return f"{n:,}"


def format_dur(sec: int) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_age(hours: float) -> str:
    if hours < 1:
        return f"{max(int(hours * 60), 1)}분 전"
    return f"{int(hours)}시간 전" if hours < 24 else f"{int(hours // 24)}일 전"


def render_rc(rc: Optional[str]) -> str:
    if not rc:
        return ""
    if rc == "NEW":
        return '<span class="rc rc-new">NEW</span>'
    if rc.startswith("UP:"):
        return f'<span class="rc rc-up">▲ {rc.split(":")[1]}</span>'
    if rc.startswith("DOWN:"):
        return f'<span class="rc rc-down">▼ {rc.split(":")[1]}</span>'
    return '<span class="rc rc-same">-</span>'


def render_cards(items: List[Dict], show_rc: bool = True) -> str:
    if not items:
        return '<div class="empty">집계된 급상승 영상이 아직 없습니다.</div>'
    cards = []
    for idx, item in enumerate(items, 1):
        rank_cls = f"rank top-{idx}" if idx <= 3 else "rank"
        vel_label = "시간당" if item["has_delta"] else "평균 시간당"
        fallback_url = f"https://www.youtube.com/shorts/{item['video_id']}" if item["is_shorts"] else f"https://www.youtube.com/watch?v={item['video_id']}"
        badges = [
            f'<span class="pill cat">{html.escape(item["category_name"])}</span>',
            f'<span class="pill vel">🔥 {vel_label} +{format_kr(item["v_vel_per_hr"])}회</span>',
        ]
        if not item["is_korean"]:
            badges.append('<span class="pill global">🌐 해외</span>')
        if item["has_delta"] and item["breakout"] >= 1.5:
            badges.append(f'<span class="pill boost">🚀 {item["breakout"]}x 급등</span>')
        if item["source"].startswith("#"):
            badges.append(f'<span class="pill tag">{html.escape(item["source"])}</span>')

        safe_ch = html.escape(item["channel"], quote=True)
        cards.append(
            f'<article class="card" data-channel="{safe_ch}" data-group="{html.escape(item["group_key"], quote=True)}">'
            f'<a class="card-link" href="{fallback_url}" target="_blank" rel="noopener noreferrer" '
            f'onclick="return openYouTube(event, \'{item["video_id"]}\', {"true" if item["is_shorts"] else "false"})">'
            f'<div class="thumb-wrap"><img src="{html.escape(item["thumbnail"])}" alt="" loading="lazy" />'
            f'<div class="rank-group"><span class="{rank_cls}">{idx}</span>{render_rc(item.get("rank_change")) if show_rc else ""}</div>'
            f'<span class="duration">{format_dur(item["duration_sec"])}</span></div>'
            f'<div class="info"><h2 class="title">{html.escape(item["title"])}</h2>'
            f'<div class="meta"><span class="channel">{html.escape(item["channel"])}</span>'
            f'<span> · 조회수 {format_kr(item["views"])}회 · {format_age(item["age_hours"])}</span></div>'
            f'<div class="badges">{"".join(badges)}</div></div></a>'
            f'<div class="card-footer"><button type="button" class="hide-btn" data-channel="{safe_ch}" onclick="hideChannel(this)">✕ 이 채널 숨기기</button></div>'
            f'</article>'
        )
    return "\n".join(cards)


def generate_html(all_items: List[Dict], cat_pool: List[Dict], shorts_items: List[Dict], trend_keywords: List[str]) -> None:
    if not os.path.exists(TEMPLATE_HTML):
        raise FileNotFoundError(f"{TEMPLATE_HTML} 파일이 없습니다. 저장소에 template.html을 추가해 주세요.")
    with open(TEMPLATE_HTML, "r", encoding="utf-8") as f:
        template = f.read()

    os.makedirs(os.path.dirname(OUTPUT_HTML), exist_ok=True)
    updated_kst = datetime.now(KST).strftime("%Y.%m.%d %H:%M KST")
    group_counts = Counter(v["group_key"] for v in cat_pool)

    cat_chips = ['<button type="button" class="cat-chip all-chip active" data-group="ALL" onclick="toggleAllCategories()">전체</button>']
    for g_key, g_label, _ in CATEGORY_GROUPS:
        cat_chips.append(
            f'<button type="button" class="cat-chip active" data-group="{g_key}" '
            f'onclick="toggleCategory(\'{g_key}\')">{g_label} <span class="chip-cnt">{group_counts.get(g_key, 0)}</span></button>'
        )
    kw_chips = "".join(f'<span class="kw-chip">#{html.escape(kw)}</span>' for kw in trend_keywords[:8])

    final_html = (
        template.replace("__UPDATED_AT__", updated_kst)
        .replace("__ALL_COUNT__", str(len(all_items)))
        .replace("__CAT_COUNT__", str(len(cat_pool)))
        .replace("__SHORTS_COUNT__", str(len(shorts_items)))
        .replace("__KW_CHIPS__", kw_chips)
        .replace("__CAT_CHIPS__", "\n".join(cat_chips))
        .replace("__ALL_CARDS__", render_cards(all_items, show_rc=True))
        .replace("__CAT_CARDS__", render_cards(cat_pool, show_rc=False))
        .replace("__SHORTS_CARDS__", render_cards(shorts_items, show_rc=True))
    )
    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(final_html)


def main() -> None:
    if not YOUTUBE_API_KEY:
        print("[오류] YOUTUBE_API_KEY 환경 변수가 없습니다.", file=sys.stderr)
        sys.exit(1)

    run_at = datetime.now(timezone.utc).isoformat()
    conn = init_db()
    candidates, trend_keywords = collect_candidate_video_ids(lookback_hours=72)
    count = fetch_and_store_snapshots(conn, candidates)
    print(f"[완료] 스냅샷 {count}개 영상 갱신")

    all_scored = score_all_videos(conn)
    long_scored = [v for v in all_scored if not v["is_shorts"]]
    shorts_scored = [v for v in all_scored if v["is_shorts"]]

    all_items = apply_and_save_rank_changes(
        conn, "all",
        select_diverse_videos(long_scored, limit=30, max_per_category=MAX_PER_CATEGORY_IN_ALL, max_per_source=MAX_PER_SOURCE_IN_ALL, max_per_channel=MAX_PER_CHANNEL),
        run_at,
    )
    cat_pool = build_category_pool(long_scored, per_group_limit=15)
    shorts_items = apply_and_save_rank_changes(
        conn, "shorts",
        select_diverse_videos(shorts_scored, limit=30, max_per_category=6, max_per_source=MAX_PER_SOURCE_IN_ALL, max_per_channel=MAX_PER_CHANNEL),
        run_at,
    )

    generate_html(all_items, cat_pool, shorts_items, trend_keywords)
    prune_old_data(conn, keep_days=10)
    conn.close()
    print(f"[완료] HTML 생성 (종합 {len(all_items)}, 카테고리 {len(cat_pool)}, 쇼츠 {len(shorts_items)})")


if __name__ == "__main__":
    main()
