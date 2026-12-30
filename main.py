import json
import math
import os
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import requests

from genres import (
    ALL_GENRE_KEYS,
    GENRES,
    SEARCH_SEEDS,
    classify_batch_with_gemini,
    classify_genre_rule,
    is_foreign_sports,
    is_korean_video,
    normalize_genre,
)

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
DB_PATH = "youtube_trending.db"
TEMPLATE_HTML = "template.html"
OUTPUT_HTML = "docs/index.html"
BASE_URL = "https://www.googleapis.com/youtube/v3"
KST = timezone(timedelta(hours=9))
KEEP_DAYS = 35
AI_VER = 2

EXTRA_POPULAR_CATS = ["1", "2", "10", "15", "17", "20", "22", "23", "24", "25", "28"]


def safe_get_json(url: str, params: Dict, timeout: int = 15) -> Dict:
    try:
        res = requests.get(url, params=params, timeout=timeout)
        return res.json()
    except Exception as e:
        return {"error": {"message": str(e)}}


def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            video_id TEXT PRIMARY KEY, title TEXT, channel_title TEXT,
            thumbnail TEXT, published_at TEXT, duration_sec INTEGER,
            source TEXT, first_seen_at TEXT,
            category_id TEXT DEFAULT '0', is_korean INTEGER DEFAULT 1,
            genre TEXT DEFAULT 'etc', ai_classified INTEGER DEFAULT 0,
            topic TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT,
            captured_at TEXT, views INTEGER, likes INTEGER, comments INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS rank_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT,
            tab TEXT, video_id TEXT, rank INTEGER
        )
    """)
    cols = {row[1] for row in cur.execute("PRAGMA table_info(videos)").fetchall()}
    migrations = {
        "category_id": "TEXT DEFAULT '0'",
        "is_korean": "INTEGER DEFAULT 1",
        "genre": "TEXT DEFAULT 'etc'",
        "ai_classified": "INTEGER DEFAULT 0",
        "topic": "TEXT DEFAULT ''",
    }
    for col, col_def in migrations.items():
        if col not in cols:
            cur.execute(f"ALTER TABLE videos ADD COLUMN {col} {col_def}")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_snap_vid_time ON snapshots(video_id, captured_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_rank_tab_run ON rank_history(tab, run_at)")
    conn.commit()
    return conn


def prune_old_data(conn: sqlite3.Connection) -> None:
    now = datetime.now(timezone.utc)
    cutoff_keep = (now - timedelta(days=KEEP_DAYS)).isoformat()
    cutoff_thin = (now - timedelta(days=7)).isoformat()
    cutoff_rank = (now - timedelta(days=14)).isoformat()
    cur = conn.cursor()
    cur.execute("DELETE FROM snapshots WHERE captured_at < ?", (cutoff_keep,))
    cur.execute("DELETE FROM videos WHERE first_seen_at < ?", (cutoff_keep,))
    cur.execute("DELETE FROM rank_history WHERE run_at < ?", (cutoff_rank,))
    cur.execute(
        """
        DELETE FROM snapshots
        WHERE captured_at < ?
          AND id NOT IN (
            SELECT MAX(id) FROM snapshots
            WHERE captured_at < ?
            GROUP BY video_id, substr(captured_at, 1, 10)
          )
        """,
        (cutoff_thin, cutoff_thin),
    )
    conn.commit()
    cur.execute("VACUUM")


def parse_duration(duration: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def fetch_google_trends_kr(limit: int = 8) -> List[str]:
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
        print(f"[경고] Google Trends 실패: {e}")
        return []


def collect_candidates(lookback_hours: int = 72) -> Tuple[Dict[str, str], List[str]]:
    candidates: Dict[str, str] = {}

    pop_res = safe_get_json(
        f"{BASE_URL}/videos",
        {"part": "id", "chart": "mostPopular", "regionCode": "KR", "maxResults": 50, "key": YOUTUBE_API_KEY},
    )
    if "error" in pop_res:
        raise RuntimeError(f"YouTube API 오류: {pop_res['error']}")
    for item in pop_res.get("items", []):
        candidates[item["id"]] = "인기차트"

    for cat_id in EXTRA_POPULAR_CATS:
        c_res = safe_get_json(
            f"{BASE_URL}/videos",
            {
                "part": "id", "chart": "mostPopular", "regionCode": "KR",
                "videoCategoryId": cat_id, "maxResults": 25, "key": YOUTUBE_API_KEY,
            },
        )
        if "error" in c_res:
            continue
        for item in c_res.get("items", []):
            vid = item["id"]
            if vid not in candidates:
                candidates[vid] = "분야차트"

    published_after = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    trend_keywords = fetch_google_trends_kr(limit=8)

    queries: List[Tuple[str, str]] = [(q, f"#{q.split()[0]}") for q, _ in SEARCH_SEEDS]
    queries.extend((kw, f"#{kw}") for kw in trend_keywords)

    for q, src_label in queries:
        res = safe_get_json(
            f"{BASE_URL}/search",
            {
                "part": "id", "q": q, "type": "video", "regionCode": "KR",
                "relevanceLanguage": "ko", "order": "viewCount",
                "publishedAfter": published_after, "maxResults": 25, "key": YOUTUBE_API_KEY,
            },
        )
        if "error" in res:
            print(f"[경고] search 오류({q}): {res['error'].get('message')}")
            break
        for item in res.get("items", []):
            vid = item.get("id", {}).get("videoId")
            if vid and vid not in candidates:
                candidates[vid] = src_label

    return candidates, trend_keywords


def build_channel_genre_hints(conn: sqlite3.Connection) -> Dict[str, str]:
    ch_counts: Dict[str, Counter] = defaultdict(Counter)
    for ch, g in conn.execute(
        "SELECT channel_title, genre FROM videos WHERE ai_classified >= ? AND genre != 'etc'",
        (AI_VER,),
    ):
        ng = normalize_genre(g)
        if ch and ng != "etc":
            ch_counts[ch][ng] += 1
    hints: Dict[str, str] = {}
    for ch, cnt in ch_counts.items():
        total = sum(cnt.values())
        if total >= 3:
            top_g, top_n = cnt.most_common(1)[0]
            if top_n / total >= 0.75:
                hints[ch] = top_g
    return hints


def fetch_and_store_snapshots(conn: sqlite3.Connection, candidates: Dict[str, str]) -> int:
    cur = conn.cursor()
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    cutoff_7d = (now - timedelta(days=7)).isoformat()
    cutoff_30d = (now - timedelta(days=30)).isoformat()

    existing_meta = {
        r[0]: (r[1], r[2], r[3])
        for r in cur.execute("SELECT video_id, genre, ai_classified, topic FROM videos").fetchall()
    }
    ch_hints = build_channel_genre_hints(conn)

    recent_ids = {
        r[0] for r in cur.execute(
            "SELECT video_id FROM videos WHERE first_seen_at >= ? ORDER BY first_seen_at DESC LIMIT 1500",
            (cutoff_7d,),
        )
    }
    older_ids = set()
    if now.hour < 6:
        older_ids = {
            r[0] for r in cur.execute(
                "SELECT video_id FROM videos WHERE first_seen_at >= ? AND first_seen_at < ? ORDER BY first_seen_at DESC LIMIT 800",
                (cutoff_30d, cutoff_7d),
            )
        }
    unclassified_ids = {
        r[0] for r in cur.execute(
            "SELECT video_id FROM videos WHERE first_seen_at >= ? AND COALESCE(ai_classified, 0) < ? LIMIT 200",
            (cutoff_30d, AI_VER),
        )
    }

    all_ids = list(set(candidates.keys()) | recent_ids | older_ids | unclassified_ids)
    stored = 0
    ai_queue: List[Dict] = []
    valid_keys_sql = ",".join(f"'{k}'" for k in ALL_GENRE_KEYS)

    for i in range(0, len(all_ids), 50):
        batch = all_ids[i : i + 50]
        res = safe_get_json(
            f"{BASE_URL}/videos",
            {"part": "snippet,statistics,contentDetails,topicDetails", "id": ",".join(batch), "key": YOUTUBE_API_KEY},
        )
        if "error" in res:
            print(f"[경고] videos.list 오류: {res['error'].get('message')}")
            continue
        for item in res.get("items", []):
            vid = item["id"]
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            views = int(stats.get("viewCount") or 0)
            likes = int(stats.get("likeCount") or 0)
            comments = int(stats.get("commentCount") or 0)
            thumbs = snippet.get("thumbnails", {})
            thumb = (
                thumbs.get("high", {}).get("url")
                or thumbs.get("medium", {}).get("url")
                or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            )
            dur = parse_duration(item.get("contentDetails", {}).get("duration", ""))
            src_label = candidates.get(vid, "추적중")
            cat_id = str(snippet.get("categoryId", "0"))
            kr_flag = 1 if is_korean_video(snippet) else 0
            topic_urls = item.get("topicDetails", {}).get("topicCategories") or []
            ch_title = snippet.get("channelTitle", "")

            prev = existing_meta.get(vid)
            already_ai = bool(prev and (prev[1] or 0) >= AI_VER and prev[0] in ALL_GENRE_KEYS)
            genre = prev[0] if already_ai else classify_genre_rule(snippet, topic_urls=topic_urls, dur_sec=dur)
            topic = prev[2] if already_ai else ""
            ai_flag = prev[1] if already_ai else 0

            if not already_ai and dur > 0 and views >= 15000:
                ai_queue.append({
                    "id": vid, "title": snippet.get("title", ""), "ch": ch_title,
                    "dur": dur, "desc": snippet.get("description", ""),
                    "tags": snippet.get("tags") or [], "cat": cat_id,
                    "topics": topic_urls, "ch_hist": ch_hints.get(ch_title, ""),
                    "views": views,
                })

            cur.execute(
                f"""
                INSERT INTO videos
                (video_id, title, channel_title, thumbnail, published_at, duration_sec, source, first_seen_at, category_id, is_korean, genre, ai_classified, topic)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET
                    title=excluded.title, channel_title=excluded.channel_title,
                    thumbnail=excluded.thumbnail, duration_sec=excluded.duration_sec,
                    category_id=excluded.category_id, is_korean=excluded.is_korean,
                    genre=CASE WHEN videos.ai_classified >= {AI_VER} AND videos.genre IN ({valid_keys_sql}) THEN videos.genre ELSE excluded.genre END
                """,
                (vid, snippet.get("title", ""), ch_title, thumb,
                 snippet.get("publishedAt", now_iso), dur, src_label, now_iso, cat_id, kr_flag, genre, ai_flag, topic),
            )
            cur.execute(
                "INSERT INTO snapshots (video_id, captured_at, views, likes, comments) VALUES (?, ?, ?, ?, ?)",
                (vid, now_iso, views, likes, comments),
            )
            stored += 1

    if ai_queue:
        ai_queue.sort(key=lambda x: x["views"], reverse=True)
        ai_results = classify_batch_with_gemini(ai_queue, batch_size=25, max_batches=16)
        for vid, (g, tp) in ai_results.items():
            cur.execute(
                "UPDATE videos SET genre=?, topic=?, ai_classified=? WHERE video_id=?",
                (g, tp, AI_VER, vid),
            )

    conn.commit()
    return stored


def calc_period_gain(
    snaps: List[Tuple[datetime, int]], now: datetime, age_hours: float,
    views_now: int, period_hours: float, v_vel: float, has_delta: bool,
) -> int:
    if age_hours <= period_hours:
        return views_now
    target = now - timedelta(hours=period_hours)
    eligible = [s for s in snaps if (now - s[0]).total_seconds() / 3600.0 >= period_hours * 0.4]
    if eligible:
        ref_dt, ref_views = min(eligible, key=lambda s: abs((s[0] - target).total_seconds()))
        elapsed_h = max((now - ref_dt).total_seconds() / 3600.0, 1.0)
        gain = max(views_now - ref_views, 0)
        return int(gain * (period_hours / elapsed_h)) if elapsed_h > period_hours * 1.15 else gain
    if period_hours == 24 and has_delta:
        return int(v_vel * 24)
    return max(views_now - snaps[0][1], 0) if len(snaps) >= 2 else 0


def is_high_buzz(sh: int, views: int, age_hours: float, v_vel: float, p1: int, p7: int, p30: int) -> bool:
    if sh == 1:
        return views >= 50000 or (age_hours <= 24.0 and v_vel >= 3000)
    if age_hours <= 24.0:
        return views >= 20000 or v_vel >= 1500
    if age_hours <= 72.0:
        return views >= 40000 or v_vel >= 1200 or p1 >= 25000
    return views >= 70000 or p7 >= 50000 or p30 >= 80000


def build_video_dataset(conn: sqlite3.Connection, run_at: str) -> Tuple[List[Dict], List[str]]:
    cur = conn.cursor()
    now = datetime.now(timezone.utc)
    rows = cur.execute(
        "SELECT video_id, title, channel_title, thumbnail, published_at, duration_sec, source, category_id, is_korean, genre, topic FROM videos"
    ).fetchall()

    all_items: List[Dict] = []
    topic_counter: Counter = Counter()

    for vid, title, ch, thumb, pub_str, dur, src, cat_id, kr_flag, genre, topic in rows:
        if dur == 0:
            continue
        if is_foreign_sports(str(cat_id or "0"), kr_flag, title, ch):
            continue
        raw_snaps = cur.execute(
            "SELECT captured_at, views, likes, comments FROM snapshots WHERE video_id=? ORDER BY captured_at ASC",
            (vid,),
        ).fetchall()
        if not raw_snaps:
            continue

        latest_t_str, views, likes, comments = raw_snaps[-1]
        latest_dt = datetime.fromisoformat(latest_t_str)
        pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
        age_hours = max((now - pub_dt).total_seconds() / 3600.0, 0.5)
        if age_hours > 744:
            continue

        snaps_dt = [(datetime.fromisoformat(s[0]), s[1]) for s in raw_snaps]
        # 극초반(0.5~2시간) 업로드 속보 영상의 속도 과대평가 방지
        eff_age = max(age_hours, 2.5)
        avg_vel = views / eff_age
        has_delta = False
        if len(snaps_dt) >= 2:
            prev_dt, prev_views = snaps_dt[-2]
            dh = (latest_dt - prev_dt).total_seconds() / 3600.0
            if dh >= 0.2:
                v_vel = max(views - prev_views, 0) / dh
                breakout = min(v_vel / (avg_vel + 100.0), 6.0)
                has_delta = True
            else:
                v_vel, breakout = avg_vel, 1.0
        else:
            v_vel, breakout = avg_vel, 1.0

        p1 = calc_period_gain(snaps_dt, now, age_hours, views, 24.0, v_vel, has_delta) if (now - latest_dt).total_seconds() <= 48 * 3600 else 0
        p7 = calc_period_gain(snaps_dt, now, age_hours, views, 168.0, v_vel, has_delta)
        p30 = calc_period_gain(snaps_dt, now, age_hours, views, 720.0, v_vel, has_delta)
        sh_flag = 1 if dur <= 180 else 0

        if not is_high_buzz(sh_flag, views, age_hours, v_vel, p1, p7, p30):
            continue

        g_clean = normalize_genre(genre)
        tp_clean = (topic or "").strip()
        if tp_clean and age_hours <= 168:
            topic_counter[tp_clean] += 1

        # 균형 잡힌 실시간 점수: 댓글 논쟁 과열(e_rate) 상한 + 총 조회수 규모 반영 + 6시간 유예 감점
        e_rate = (likes + 1.5 * comments) / (views + 100.0)
        like_rate = likes / (views + 100.0)
        comm_rate = comments / (views + 100.0)

        live_score = 0.0
        if age_hours <= 168 and (now - latest_dt).total_seconds() <= 48 * 3600:
            raw_sc = (
                0.9 * math.log1p(v_vel)
                + 0.65 * math.log1p(views)
                + 1.5 * math.log1p(breakout)
                + 0.65 * math.log1p(min(e_rate * 100.0, 10.0))
            )
            decay = 1.0 + (max(age_hours - 6.0, 0.0) / 60.0) ** 1.25
            live_score = round(raw_sc / decay, 2)

        all_items.append({
            "id": vid, "t": title, "ch": ch, "th": thumb, "dur": dur,
            "sh": sh_flag, "kr": 1 if kr_flag == 1 else 0,
            "g": g_clean, "tp": tp_clean, "v": views, "lk": likes, "cm": comments,
            "vel": int(v_vel), "hd": 1 if has_delta else 0, "br": round(breakout, 2),
            "lr": round(like_rate, 4), "cr": round(comm_rate, 5),
            "age": round(age_hours, 1), "src": src,
            "sc": live_score, "p1": p1, "p7": p7, "p30": p30, "rc": "",
        })

    long_live = sorted([x for x in all_items if x["sh"] == 0 and x["sc"] > 0], key=lambda x: x["sc"], reverse=True)
    last_row = cur.execute("SELECT MAX(run_at) FROM rank_history WHERE tab='live'").fetchone()
    prev_ranks: Dict[str, int] = {}
    if last_row and last_row[0]:
        prev_ranks = dict(cur.execute("SELECT video_id, rank FROM rank_history WHERE tab='live' AND run_at=?", (last_row[0],)).fetchall())
    for idx, item in enumerate(long_live[:100], 1):
        vid = item["id"]
        if prev_ranks:
            if vid not in prev_ranks:
                item["rc"] = "NEW"
            else:
                diff = prev_ranks[vid] - idx
                item["rc"] = f"U{diff}" if diff > 0 else (f"D{abs(diff)}" if diff < 0 else "S")
        cur.execute("INSERT INTO rank_history (run_at, tab, video_id, rank) VALUES (?, 'live', ?, ?)", (run_at, vid, idx))
    conn.commit()

    picked: Dict[str, Dict] = {}
    for sh_flag, top_k in ((0, 150), (1, 80)):
        sub = [x for x in all_items if x["sh"] == sh_flag]
        for key in ("sc", "p1", "p7", "p30"):
            for it in sorted([x for x in sub if x[key] > 0], key=lambda x: x[key], reverse=True)[:top_k]:
                picked[it["id"]] = it

    for g_key, _, _ in GENRES:
        for sh_flag, limits in ((0, (("sc", 30), ("p1", 20), ("p7", 20), ("p30", 15))), (1, (("sc", 10), ("p1", 8)))):
            sub = [x for x in all_items if x["sh"] == sh_flag and x["g"] == g_key]
            for key, lim in limits:
                for it in sorted([x for x in sub if x[key] > 0], key=lambda x: x[key], reverse=True)[:lim]:
                    picked[it["id"]] = it

    emerging_topics = [tp for tp, cnt in topic_counter.most_common(10) if cnt >= 2]
    return list(picked.values()), emerging_topics


def generate_html(videos: List[Dict], trend_keywords: List[str]) -> None:
    if not os.path.exists(TEMPLATE_HTML):
        raise FileNotFoundError(f"{TEMPLATE_HTML} 파일이 없습니다.")
    with open(TEMPLATE_HTML, "r", encoding="utf-8") as f:
        template = f.read()

    os.makedirs(os.path.dirname(OUTPUT_HTML), exist_ok=True)
    updated_kst = datetime.now(KST).strftime("%Y.%m.%d %H:%M KST")
    payload = {
        "updated": updated_kst,
        "genres": [[k, label] for k, label, _ in GENRES],
        "trends": trend_keywords,
        "videos": videos,
    }
    safe_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    final_html = template.replace("__UPDATED_AT__", updated_kst).replace("__DATA_JSON__", safe_json)
    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(final_html)


def main() -> None:
    if not YOUTUBE_API_KEY:
        print("[오류] YOUTUBE_API_KEY 환경 변수가 없습니다.", file=sys.stderr)
        sys.exit(1)
    run_at = datetime.now(timezone.utc).isoformat()
    conn = init_db()
    candidates, google_trends = collect_candidates(lookback_hours=72)
    count = fetch_and_store_snapshots(conn, candidates)
    print(f"[완료] 스냅샷 {count}개 갱신")
    videos, ai_topics = build_video_dataset(conn, run_at)
    merged_trends: List[str] = []
    for kw in ai_topics + google_trends:
        if kw and kw not in merged_trends:
            merged_trends.append(kw)
    generate_html(videos, merged_trends[:12])
    prune_old_data(conn)
    conn.close()
    print(f"[완료] HTML 생성 (총 {len(videos)}개 영상, 신규 화제 {len(ai_topics)}개)")


if __name__ == "__main__":
    main()
