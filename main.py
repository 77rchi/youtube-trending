import html
import math
import os
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Dict, List

import requests

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
DB_PATH = "youtube_trending.db"
OUTPUT_HTML = "docs/index.html"
BASE_URL = "https://www.googleapis.com/youtube/v3"
KST = timezone(timedelta(hours=9))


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
            first_seen_at TEXT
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
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_snap_vid_time ON snapshots(video_id, captured_at)"
    )
    conn.commit()
    return conn


def prune_old_data(conn: sqlite3.Connection, keep_days: int = 10) -> None:
    """Git 저장소 비대화를 막기 위해 오래된 영상 및 스냅샷 자동 삭제"""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
    cur = conn.cursor()
    cur.execute("DELETE FROM snapshots WHERE captured_at < ?", (cutoff,))
    cur.execute("DELETE FROM videos WHERE first_seen_at < ?", (cutoff,))
    cur.execute("DELETE FROM external_mentions WHERE updated_at < ?", (cutoff,))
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


def collect_candidate_video_ids(lookback_hours: int = 72) -> Dict[str, str]:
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

    # 2) Google Trends 급상승 키워드 기반 최근 영상 검색
    # 하루 4회 실행 × 회당 10개 키워드 = 일 40회 (무료 한도 내 안전하게 운영)
    published_after = (
        datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    for kw in fetch_google_trends_kr(limit=10):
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

    return candidates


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

            cur.execute(
                """
                INSERT OR IGNORE INTO videos
                (video_id, title, channel_title, thumbnail, published_at, duration_sec, source, first_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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


def calculate_trending_rank(
    conn: sqlite3.Connection,
    content_type: str = "long",
    min_views: int = 5000,
    top_n: int = 30,
    half_life_hours: float = 36.0,
) -> List[Dict]:
    cur = conn.cursor()
    now = datetime.now(timezone.utc)
    results = []

    videos = cur.execute(
        """
        SELECT video_id, title, channel_title, thumbnail, published_at, duration_sec, source
        FROM videos
        """
    ).fetchall()

    for vid, title, channel, thumbnail, pub_str, duration_sec, source in videos:
        # 180초 초과 = 롱폼, 180초 이하 = 쇼츠 (0초는 라이브/예정작 제외)
        if duration_sec == 0:
            continue
        if content_type == "long" and duration_sec <= 180:
            continue
        if content_type == "shorts" and duration_sec > 180:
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

        if age_hours > 168:  # 7일 초과 영상 제외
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

        url = (
            f"https://www.youtube.com/shorts/{vid}"
            if content_type == "shorts"
            else f"https://youtu.be/{vid}"
        )

        results.append(
            {
                "score": round(final_score, 2),
                "video_id": vid,
                "url": url,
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
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:top_n]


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


def render_cards(items: List[Dict]) -> str:
    if not items:
        return '<div class="empty">아직 집계된 영상이 없습니다. 잠시 후 다시 확인해 주세요.</div>'

    cards = []
    for idx, item in enumerate(items, 1):
        rank_cls = f"rank top-{idx}" if idx <= 3 else "rank"
        vel_label = "시간당" if item["has_delta"] else "평균 시간당"
        vel_text = f"🔥 {vel_label} +{format_kr_number(item['v_vel_per_hr'])}회"

        badges = [f'<span class="pill vel">{vel_text}</span>']
        if item["has_delta"] and item["breakout"] >= 1.5:
            badges.append(f'<span class="pill boost">🚀 {item["breakout"]}x 급등</span>')
        if item["source"].startswith("#"):
            badges.append(f'<span class="pill tag">{html.escape(item["source"])}</span>')

        card_html = f"""
        <a class="card" href="{item['url']}" target="_blank" rel="noopener noreferrer">
          <div class="thumb-wrap">
            <img src="{html.escape(item['thumbnail'])}" alt="" loading="lazy" />
            <span class="{rank_cls}">{idx}</span>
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
        """
        cards.append(card_html)
    return "\n".join(cards)


def generate_html(long_items: List[Dict], shorts_items: List[Dict]) -> None:
    os.makedirs(os.path.dirname(OUTPUT_HTML), exist_ok=True)
    updated_kst = datetime.now(KST).strftime("%Y.%m.%d %H:%M KST")

    template = """<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="theme-color" content="#0f0f0f" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <title>실시간 유튜브 인급동</title>
  <style>
    :root {
      --bg: #0f0f0f;
      --card: #1a1a1a;
      --text: #f1f1f1;
      --muted: #aaaaaa;
      --accent: #ff0033;
      --border: #2a2a2a;
    }
    * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif;
    }
    header {
      position: sticky;
      top: 0;
      z-index: 20;
      background: rgba(15, 15, 15, 0.94);
      backdrop-filter: blur(10px);
      border-bottom: 1px solid var(--border);
      padding: 14px 16px 0;
    }
    .header-top {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      margin-bottom: 12px;
    }
    h1 {
      margin: 0;
      font-size: 18px;
      font-weight: 800;
      letter-spacing: -0.3px;
    }
    h1 span { color: var(--accent); }
    .updated {
      font-size: 11px;
      color: var(--muted);
    }
    .tabs {
      display: flex;
      gap: 8px;
    }
    .tab-btn {
      flex: 1;
      border: none;
      background: transparent;
      color: var(--muted);
      font-size: 14px;
      font-weight: 700;
      padding: 10px 0;
      border-bottom: 2.5px solid transparent;
      cursor: pointer;
    }
    .tab-btn.active {
      color: var(--text);
      border-bottom-color: var(--accent);
    }
    main {
      max-width: 680px;
      margin: 0 auto;
      padding: 12px 12px 48px;
    }
    .list { display: none; flex-direction: column; gap: 14px; }
    .list.active { display: flex; }
    .card {
      display: block;
      text-decoration: none;
      color: inherit;
      background: var(--card);
      border-radius: 14px;
      overflow: hidden;
      border: 1px solid var(--border);
      transition: transform 0.12s ease;
    }
    .card:active { transform: scale(0.985); }
    .thumb-wrap {
      position: relative;
      width: 100%;
      aspect-ratio: 16 / 9;
      background: #000;
      overflow: hidden;
    }
    .thumb-wrap img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }
    .rank {
      position: absolute;
      top: 10px;
      left: 10px;
      min-width: 28px;
      height: 28px;
      padding: 0 7px;
      border-radius: 8px;
      background: rgba(0, 0, 0, 0.78);
      color: #fff;
      font-weight: 800;
      font-size: 14px;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .rank.top-1 { background: #ff0033; }
    .rank.top-2 { background: #ff6b00; }
    .rank.top-3 { background: #e09f00; color: #111; }
    .duration {
      position: absolute;
      bottom: 8px;
      right: 8px;
      background: rgba(0, 0, 0, 0.82);
      color: #fff;
      font-size: 12px;
      font-weight: 600;
      padding: 2px 6px;
      border-radius: 5px;
    }
    .info { padding: 12px 14px 14px; }
    .title {
      margin: 0 0 6px;
      font-size: 15px;
      line-height: 1.38;
      font-weight: 700;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .meta {
      font-size: 12.5px;
      color: var(--muted);
      margin-bottom: 10px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .channel { color: #d8d8d8; font-weight: 600; }
    .badges {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .pill {
      font-size: 11.5px;
      font-weight: 700;
      padding: 4px 8px;
      border-radius: 999px;
    }
    .pill.vel {
      background: rgba(255, 0, 51, 0.16);
      color: #ff6b81;
    }
    .pill.boost {
      background: rgba(255, 193, 7, 0.18);
      color: #ffd43b;
    }
    .pill.tag {
      background: rgba(255, 255, 255, 0.08);
      color: #cccccc;
    }
    .empty {
      text-align: center;
      color: var(--muted);
      padding: 48px 16px;
      font-size: 14px;
    }
  </style>
</head>
<body>
  <header>
    <div class="header-top">
      <h1><span>●</span> 실시간 인급동</h1>
      <span class="updated">6시간 주기 · __UPDATED_AT__</span>
    </div>
    <div class="tabs">
      <button class="tab-btn active" onclick="switchTab('long', this)">🎬 롱폼 (__LONG_COUNT__)</button>
      <button class="tab-btn" onclick="switchTab('shorts', this)">⚡ 쇼츠 (__SHORTS_COUNT__)</button>
    </div>
  </header>

  <main>
    <section id="tab-long" class="list active">
      __LONG_CARDS__
    </section>
    <section id="tab-shorts" class="list">
      __SHORTS_CARDS__
    </section>
  </main>

  <script>
    function switchTab(name, btn) {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.list').forEach(el => el.classList.remove('active'));
      btn.classList.add('active');
      document.getElementById('tab-' + name).classList.add('active');
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  </script>
</body>
</html>
"""

    final_html = (
        template.replace("__UPDATED_AT__", updated_kst)
        .replace("__LONG_COUNT__", str(len(long_items)))
        .replace("__SHORTS_COUNT__", str(len(shorts_items)))
        .replace("__LONG_CARDS__", render_cards(long_items))
        .replace("__SHORTS_CARDS__", render_cards(shorts_items))
    )

    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(final_html)


def main() -> None:
    if not YOUTUBE_API_KEY:
        print("[오류] YOUTUBE_API_KEY 환경 변수가 설정되지 않았습니다.", file=sys.stderr)
        sys.exit(1)

    conn = init_db()
    candidates = collect_candidate_video_ids(lookback_hours=72)
    count = fetch_and_store_snapshots(conn, candidates)
    print(f"[완료] 스냅샷 {count}개 영상 갱신")

    long_items = calculate_trending_rank(conn, content_type="long", top_n=30)
    shorts_items = calculate_trending_rank(conn, content_type="shorts", top_n=30)

    generate_html(long_items, shorts_items)
    prune_old_data(conn, keep_days=10)
    conn.close()
    print(f"[완료] HTML 생성 (롱폼 {len(long_items)}개, 쇼츠 {len(shorts_items)}개)")


if __name__ == "__main__":
    main()
