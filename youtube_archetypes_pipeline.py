import os
import re
import json
import time
import isodate
import pandas as pd
from datetime import datetime, timezone
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google import genai
from pydantic import BaseModel

# ==========================================
# 1. API KEYS & CONFIGURATION
# ==========================================
YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

CREATORS = {
"Smosh": "UCY30JRSgfhYXA6i6xX1erWg",
"PewDiePie": "UC-lHJZR3Gqxm24_Vd_AJ5Yw",
"MrBeast": "UCX6OQ3DkcsbYNE6H8uQQuVA",
"Markiplier": "UC7_YxT-KID8kRbqZo7MyscQ",
"Jacksepticeye": "UCYzPXprvl5Y-Sf0g4vX-m6g",
"nigahiga": "UCSAUGyc_xA8uYzaIVG6MESQ",
"Jenna Marbles": "UC9gFih9rw0zNCK3ZtoKQQyA",
"shane": "UCV9_KinVpV-snHe3C3n1hvA",
"shane2": "UCAVojJ1k03GZzjSbdXXunkw",
"Casey Neistat": "UCtinbF-Q-fVthA0qrFQTgXQ",
"Emma Chamberlain": "UC78cxCAcp7JfQPgKxYdyGrg",
"David Dobrik": "UCmh5gdwCx6lN7gEC20leNVA",
"Tana Mongeau": "UClWD8su9Sk6GzZDwy9zs3_w",
"James Charles": "UCucot-Zp428OwkyRm2I7v2Q",
"Rhett & Link (GMM)": "UC4PooiX37Pld1T8J5SYT-SQ",
"MKBHD": "UCBJycsmduvYEL83R_U4JriQ",
"Mark Rober": "UCY1kMZp36IQSyNx_9h4mpCg",
"Dude Perfect": "UCRijo3ddMTht_IHyNSNXpNQ",
"DanTDM": "UCS5Oz6CHmeoF7vSad0qqXfw",
"Cody Ko": "UCfp86n--4JvqKbunwSI2lYQ",
"Danny Gonzalez": "UCSUf5_EPEfl4zlBKZHkZdmw",
"Drew Gooden": "UCTSRIY3GLFYIpkR2QwyeklA",
"Ray William Johnson": "UCGt7X90Au6BV8rf49BiM6Dg",
"Liza Koshy": "UCxSz6JVYmzVhtkraHWZC7HQ",
"Kai Cenat": "UCvC4D8onUfXzvjTOM-dBfEA",
"PhilipDeFranco": "UClFSU9_bUb4Rc6OYfTt5SPw",
"charlotteissocoollike": "UCmQXOAse-VnzuXHebX5I77g",
"ijustine": "UCey_c7U86mJGz1VJWH5CYPA",
"Epic Meal Time": "UCYjk_zY-iYR8YNfJmuzd70A",
"H3": "UCLtREJY21xRfCuEKvdki1Kw",
"IShowSpeed": "UCWsDFcIhY2DBi3GB5uykGXA",
"Ryan Trahan": "UCnmGIkw-KdI0W5siakKPKog",
"Trisha Paytas": "UCF2oW5-MO8dB6ul9WH9xi0A",
"Jeffree Star": "UCkvK_5omS-42Ovgah8KRKtg",
"zoella": "UCWRV5AVOlKJR1Flvgt310Cw",
"Filthy Frank": "UCkitABalXafr-NqceQdDXtg",
"idubbbzTV": "UC4USoIAL9qcsx5nCZV_QRnA",
"penguinz0": "UCq6VFHwMzcMXbuKyG7SQYIg",
}

START_YEAR = 2025
END_YEAR = 2026
START_DATE = datetime(START_YEAR, 1, 1, tzinfo=timezone.utc)
END_DATE = datetime(END_YEAR, 12, 31, 23, 59, 59, tzinfo=timezone.utc)

MIN_DURATION_SEC = 90
MIN_VIEWS = 500_000
MAX_VIDEOS_PER_CREATOR = 1500
CANDIDATES_PER_YEAR = 32   # Audited per year (32 * 19 yrs = ~600 LLM calls, well within free daily quota)
TOP_K_PER_QUADRANT = 3     # Top 3 per quadrant per year exported to the aggregated summary
OUTPUT_DIR = "youtube_archetypes_2008_2026"

TIMESTAMP_REGEX = re.compile(r"\b\d{1,2}:\d{2}\b")

youtube = build("youtube", "v3", developerKey=YOUTUBE_API_KEY)
ai_client = genai.Client(api_key=GEMINI_API_KEY)


# ==========================================
# 2. STRUCTURED LLM AUDIT SCHEMA
# ==========================================
class ReplayAudit(BaseModel):
    llm_replay_score: int        # 0 to 10 (10 = strong ongoing rewatch/relisten/cultural classic)
    ongoing_activity_2026: bool  # True if newest comments show real activity long after upload
    primary_behavior: str        # e.g. "Music/song repeat", "Comfort rewatch", "One-time news/drama", "Viral stunt"
    evidence_note: str           # 1-sentence justification grounded in the actual comments


# ==========================================
# 3. DATA COLLECTION & SCORING FUNCTIONS
# ==========================================
def get_channel_baselines(channel_ids: list[str]) -> dict:
    baselines = {}
    for i in range(0, len(channel_ids), 50):
        batch = channel_ids[i : i + 50]
        res = youtube.channels().list(
            part="snippet,statistics,contentDetails",
            id=",".join(batch),
        ).execute()
        for item in res.get("items", []):
            cid = item["id"]
            subs = max(int(item["statistics"].get("subscriberCount", 1)), 1)
            uploads_id = item["contentDetails"]["relatedPlaylists"]["uploads"]
            baselines[cid] = {"subs": subs, "uploads_playlist": uploads_id}
    return baselines


def scan_uploads_by_date(uploads_playlist_id: str) -> list[str]:
    video_ids = []
    next_page = None
    while len(video_ids) < MAX_VIDEOS_PER_CREATOR:
        res = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=uploads_playlist_id,
            maxResults=50,
            pageToken=next_page,
        ).execute()

        stop_paging = False
        for item in res.get("items", []):
            pub_str = item["contentDetails"].get("videoPublishedAt")
            if not pub_str:
                continue
            pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
            if pub_dt > END_DATE:
                continue
            if pub_dt < START_DATE:
                stop_paging = True
                break
            video_ids.append(item["contentDetails"]["videoId"])

        next_page = res.get("nextPageToken")
        if stop_paging or not next_page:
            break
    return video_ids


def get_format_bucket(duration_min: float) -> str:
    if duration_min < 5.0:
        return "Short/Music"
    elif duration_min <= 20.0:
        return "Mid-Length"
    return "Long-Form"


def get_video_metrics(video_ids: list[str], creator_name: str, subs: int) -> list[dict]:
    rows = []
    now_utc = datetime.now(timezone.utc)
    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        res = youtube.videos().list(
            part="snippet,statistics,contentDetails",
            id=",".join(batch),
        ).execute()

        for item in res.get("items", []):
            stats = item.get("statistics", {})
            views = int(stats.get("viewCount", 0))
            if views < MIN_VIEWS:
                continue

            dur_sec = int(isodate.parse_duration(item["contentDetails"].get("duration", "PT0S")).total_seconds())
            if dur_sec < MIN_DURATION_SEC:
                continue

            likes = int(stats.get("likeCount", 0))
            comments = int(stats.get("commentCount", 0))
            pub_dt = datetime.fromisoformat(item["snippet"]["publishedAt"].replace("Z", "+00:00"))
            dur_min = round(dur_sec / 60, 2)

            rows.append({
                "year": pub_dt.year,
                "creator": creator_name,
                "video_id": item["id"],
                "title": item["snippet"]["title"],
                "published_at": pub_dt.strftime("%Y-%m-%d"),
                "pub_dt": pub_dt,
                "age_days": max((now_utc - pub_dt).days, 1),
                "duration_min": dur_min,
                "format_bucket": get_format_bucket(dur_min),
                "views": views,
                "subs": subs,
                "outbreak_ratio": round(views / subs, 2),
                "like_rate_pct": round((likes / views) * 100, 3),
                "comment_rate_pct": round((comments / views) * 100, 4),
                "total_comments": comments,
                "url": f"https://www.youtube.com/watch?v={item['id']}",
            })
    return rows


def analyze_comments_and_velocity(video_id: str, title: str, pub_dt: datetime, duration_min: float) -> dict:
    """
    1. Measures true comment velocity (how many days it took the 100 newest comments to accumulate,
       and how long after upload those comments are still arriving).
    2. Extracts top 'relevance' + newest 'time' comments and grades replay intent with Gemini Flash.
    """
    now_utc = datetime.now(timezone.utc)
    top_comments = []
    new_comments = []
    new_dates = []
    timestamp_hits = 0

    try:
        rel_res = youtube.commentThreads().list(
            part="snippet",
            videoId=video_id,
            order="relevance",
            maxResults=60,
            textFormat="plainText",
        ).execute()
        for item in rel_res.get("items", []):
            snip = item["snippet"]["topLevelComment"]["snippet"]
            c_date = snip["publishedAt"][:10]
            txt = snip["textDisplay"].replace("\n", " ")[:180]
            top_comments.append(f"[{c_date}] {txt}")
            if TIMESTAMP_REGEX.search(txt):
                timestamp_hits += 1

        time_res = youtube.commentThreads().list(
            part="snippet",
            videoId=video_id,
            order="time",
            maxResults=100,
            textFormat="plainText",
        ).execute()
        for item in time_res.get("items", []):
            snip = item["snippet"]["topLevelComment"]["snippet"]
            c_dt = datetime.fromisoformat(snip["publishedAt"].replace("Z", "+00:00"))
            new_dates.append(c_dt)
            if len(new_comments) < 60:
                txt = snip["textDisplay"].replace("\n", " ")[:180]
                new_comments.append(f"[{snip['publishedAt'][:10]}] {txt}")
    except HttpError:
        return {
            "recent_comments_per_day": 0.0,
            "days_since_last_comment": 9999,
            "median_comment_lag_days": 0,
            "timestamps_per_min": 0.0,
            "llm_replay_score": 0,
            "ongoing_activity_2026": False,
            "primary_behavior": "Comments disabled",
            "evidence_note": "Comments unavailable via API.",
            "sample_recent_comments": "",
        }

    # Comment velocity calculations
    if len(new_dates) >= 2:
        span_days = max((new_dates[0] - new_dates[-1]).total_seconds() / 86400.0, 0.05)
        recent_comments_per_day = round(len(new_dates) / span_days, 2)
        days_since_last_comment = max((now_utc - new_dates[0]).days, 0)
        lags = sorted([max((d - pub_dt).days, 0) for d in new_dates])
        median_lag = lags[len(lags) // 2]
    elif len(new_dates) == 1:
        recent_comments_per_day = 0.01
        days_since_last_comment = max((now_utc - new_dates[0]).days, 0)
        median_lag = max((new_dates[0] - pub_dt).days, 0)
    else:
        recent_comments_per_day = 0.0
        days_since_last_comment = 9999
        median_lag = 0

    timestamps_per_min = round(timestamp_hits / max(min(duration_min, 15.0), 1.0), 3)

    # LLM Qualitative Replay Grade (Gemini 2.5 Flash free tier)
    prompt = f"""
    Analyze whether viewers repeatedly rewatch/relisten to this YouTube video over time vs. watching once at launch.
    Video: "{title}" | Upload Date: {pub_dt.strftime('%Y-%m-%d')} | Duration: {duration_min} min | Today: 2026-12-04
    Recent Comment Velocity: {recent_comments_per_day} comments/day | Days Since Last Comment: {days_since_last_comment}

    TOP COMMENTS (by relevance):
    {chr(10).join(top_comments[:35])}

    NEWEST COMMENTS (by date):
    {chr(10).join(new_comments[:35])}

    Score llm_replay_score from 0 to 10:
    - 8-10: Clear repeat listening/rewatching (music on repeat, comfort rewatch, iconic quotes, active comments years later).
    - 4-7: Moderate revisit value or nostalgic check-ins mixed with launch reactions.
    - 0-3: One-time news, drama update, or shock stunt watched once and forgotten.
    """

    try:
        resp = ai_client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": ReplayAudit,
            },
        )
        audit = json.loads(resp.text)
    except Exception as e:
        audit = {
            "llm_replay_score": 0,
            "ongoing_activity_2026": False,
            "primary_behavior": "LLM fallback",
            "evidence_note": str(e)[:100],
        }

    time.sleep(4.2)  # Keeps requests safely inside free-tier RPM limits

    return {
        "recent_comments_per_day": recent_comments_per_day,
        "days_since_last_comment": days_since_last_comment,
        "median_comment_lag_days": median_lag,
        "timestamps_per_min": timestamps_per_min,
        "llm_replay_score": audit["llm_replay_score"],
        "ongoing_activity_2026": audit["ongoing_activity_2026"],
        "primary_behavior": audit["primary_behavior"],
        "evidence_note": audit["evidence_note"],
        "sample_recent_comments": " | ".join(new_comments[:3]),
    }


# ==========================================
# 4. MAIN YEAR-BY-YEAR EXECUTION & AGGREGATION
# ==========================================
def run_full_pipeline():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print("Step 1: Fetching channel baselines...")
    valid_ids = [cid for cid in CREATORS.values() if cid.startswith("UC")]
    baselines = get_channel_baselines(valid_ids)

    all_videos = []
    for name, cid in CREATORS.items():
        if cid not in baselines:
            continue
        print(f"Step 2: Scanning uploads for {name}...")
        vid_ids = scan_uploads_by_date(baselines[cid]["uploads_playlist"])
        all_videos.extend(get_video_metrics(vid_ids, name, baselines[cid]["subs"]))

    df_all = pd.DataFrame(all_videos).drop_duplicates(subset=["video_id"])
    print(f"\nFound {len(df_all)} qualifying videos across {START_YEAR}–{END_YEAR}.")

    yearly_files = []
    yearly_tops = []

    for prev_yr in range(2008, START_YEAR):
        prev_path = os.path.join(OUTPUT_DIR, f"year_{prev_yr}.csv")
        if os.path.exists(prev_path):
            df_prev = pd.read_csv(prev_path)
            yearly_files.append(df_prev)
            for arch in ["Smash Hit", "Cult Hit", "Viral Spectacle", "One-Time Small Watch"]:
                sub = df_prev[df_prev["archetype"] == arch].copy()
                if arch in ["Smash Hit", "Cult Hit"]:
                    sub = sub.sort_values(["longevity_index", "views"], ascending=[False, False])
                elif arch == "Viral Spectacle":
                    sub = sub.sort_values(["views", "longevity_index"], ascending=[False, True])
                else:
                    sub = sub.sort_values(["longevity_index", "views"], ascending=[True, True])
                yearly_tops.append(sub.head(TOP_K_PER_QUADRANT))

    for yr in range(START_YEAR, END_YEAR + 1):
        df_yr = df_all[df_all["year"] == yr].copy()
        if df_yr.empty:
            continue

        df_yr["sample_priority"] = (
            df_yr["views"].rank(pct=True) * 0.45
            + df_yr["outbreak_ratio"].rank(pct=True) * 0.30
            + df_yr["like_rate_pct"].rank(pct=True) * 0.25
        )
        candidates = df_yr.sort_values("sample_priority", ascending=False).head(CANDIDATES_PER_YEAR).copy()

        print(f"\n[{yr}] Auditing {len(candidates)} videos (comment velocity + LLM replay check)...")
        audit_rows = [
            analyze_comments_and_velocity(r["video_id"], r["title"], r["pub_dt"], r["duration_min"])
            for _, r in candidates.iterrows()
        ]
        df_scored = pd.concat([candidates.drop(columns=["pub_dt"]), pd.DataFrame(audit_rows, index=candidates.index)], axis=1)

        format_bonus = []
        for _, r in df_scored.iterrows():
            if r["format_bucket"] == "Short/Music":
                format_bonus.append(r["like_rate_pct"] * 10 + r["outbreak_ratio"])
            else:
                format_bonus.append(r["timestamps_per_min"] * 10 + r["like_rate_pct"])
        df_scored["format_signal"] = format_bonus

        df_scored["longevity_index"] = (
            df_scored["llm_replay_score"].rank(pct=True) * 45
            + df_scored["recent_comments_per_day"].rank(pct=True) * 35
            + df_scored["format_signal"].rank(pct=True) * 20
        ).round(1)

        v_med = df_scored["views"].median()
        l_med = df_scored["longevity_index"].median()

        def label_archetype(r):
            high_views = r["views"] >= v_med
            high_replay = r["longevity_index"] >= l_med
            if high_views and high_replay:
                return "Smash Hit"
            elif not high_views and high_replay:
                return "Cult Hit"
            elif high_views and not high_replay:
                return "Viral Spectacle"
            return "One-Time Small Watch"

        df_scored["archetype"] = df_scored.apply(label_archetype, axis=1)
        df_scored = df_scored.sort_values(["longevity_index", "views"], ascending=[False, False])

        yr_path = os.path.join(OUTPUT_DIR, f"year_{yr}.csv")
        df_scored.to_csv(yr_path, index=False)
        yearly_files.append(df_scored)
        print(f"    -> Saved {yr_path}")

        for arch in ["Smash Hit", "Cult Hit", "Viral Spectacle", "One-Time Small Watch"]:
            sub = df_scored[df_scored["archetype"] == arch].copy()
            if arch in ["Smash Hit", "Cult Hit"]:
                sub = sub.sort_values(["longevity_index", "views"], ascending=[False, False])
            elif arch == "Viral Spectacle":
                sub = sub.sort_values(["views", "longevity_index"], ascending=[False, True])
            else:
                sub = sub.sort_values(["longevity_index", "views"], ascending=[True, True])
            yearly_tops.append(sub.head(TOP_K_PER_QUADRANT))

    if yearly_files:
        pd.concat(yearly_files, ignore_index=True).to_csv(
            os.path.join(OUTPUT_DIR, "all_audited_2008_2026.csv"), index=False
        )
    if yearly_tops:
        tops_path = os.path.join(OUTPUT_DIR, "master_yearly_tops_2008_2026.csv")
        pd.concat(yearly_tops, ignore_index=True).to_csv(tops_path, index=False)
        print(f"\nAll done! Upload '{tops_path}' (or 'all_audited_2008_2026.csv') here to review the final rankings.")


if __name__ == "__main__":
    run_full_pipeline()
