
import os
import re
import time
from datetime import datetime, timezone
from dateutil.relativedelta import relativedelta

import pandas as pd
import streamlit as st
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

st.set_page_config(page_title="YouTube Hashtag Frequency", page_icon="🔎", layout="wide")

CUSTOM_CSS = """
<style>
    .big-title { font-size: 2.2rem; font-weight: 800; margin-bottom: .25rem; }
    .subtitle { color: #667085; margin-bottom: 1.25rem; }
    .footer-note { color: #98A2B3; font-size: 0.85rem; }
    .chip { display:inline-block; padding:.25rem .6rem; border-radius:999px; background:#EEF2FF; color:#3730A3; font-weight:600; margin-right:.3rem; }
    .card {
        border: 1px solid rgba(0,0,0,.06);
        border-radius: 14px;
        padding: 1rem 1.25rem;
        background: #ffffffcc;
        box-shadow: 0 2px 12px rgba(0,0,0,.04);
    }
    .metric-card { text-align:center; }
    .stDataFrame { border-radius: 12px; overflow: hidden; }
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

def normalize_hashtag(tag: str) -> str:
    tag = (tag or "").strip()
    if not tag:
        return tag
    if not tag.startswith("#"):
        tag = "#" + tag
    tag = re.sub(r"\s+", "", tag)
    return tag

def build_matcher(hashtag: str):
    core = hashtag.lstrip("#")
    pattern = rf"(?i)(?<!\w)#{re.escape(core)}(?!\w)"
    return re.compile(pattern)

def isoformat_z(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

def chunks(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]

@st.cache_data(show_spinner=False)
def search_videos(api_key: str, query: str, published_after: str, published_before: str, max_pages: int, sleep_s: float):
    youtube = build("youtube", "v3", developerKey=api_key)
    rows, pages, token = [], 0, None
    while True:
        try:
            req = youtube.search().list(
                q=query, part="snippet", type="video", maxResults=50, order="date",
                publishedAfter=published_after, publishedBefore=published_before, pageToken=token
            )
            resp = req.execute()
        except HttpError as e:
            raise RuntimeError(f"search.list failed: {e}")
        items = resp.get("items", [])
        for it in items:
            sn = it["snippet"]
            rows.append({
                "videoId": it["id"]["videoId"],
                "title": sn.get("title", ""),
                "description": sn.get("description", ""),
                "channelId": sn.get("channelId", ""),
                "channelTitle": sn.get("channelTitle", ""),
                "publishedAt_search": sn.get("publishedAt", ""),
            })
        token = resp.get("nextPageToken")
        pages += 1
        if not token or pages >= max_pages: break
        if sleep_s > 0: time.sleep(sleep_s)
    return rows

@st.cache_data(show_spinner=False)
def enrich_with_videos_list(api_key: str, ids: list[str]):
    youtube = build("youtube", "v3", developerKey=api_key)
    meta = {}
    for group in chunks(ids, 50):
        try:
            resp = youtube.videos().list(id=",".join(group), part="snippet").execute()
        except HttpError as e:
            raise RuntimeError(f"videos.list failed: {e}")
        for it in resp.get("items", []):
            sn = it.get("snippet", {})
            meta[it["id"]] = {
                "tags": sn.get("tags", []),
                "publishedAt": sn.get("publishedAt", None),
                "defaultLanguage": sn.get("defaultLanguage", None),
            }
    return meta

def count_hashtag(df: pd.DataFrame, hashtag: str) -> pd.DataFrame:
    matcher = build_matcher(hashtag)
    def count_row(row):
        text_parts = [
            row.get("title") or "",
            row.get("description") or "",
            " ".join("#"+t for t in (row.get("tags") or []))
        ]
        text = " \\n".join(text_parts)
        return len(matcher.findall(text))
    df["hashtag_occurrences"] = df.apply(count_row, axis=1)
    df["has_hashtag"] = df["hashtag_occurrences"] > 0
    return df

st.markdown('<div class="big-title">🔎 YouTube Hashtag Frequency</div>', unsafe_allow_html=True)
st.markdown('<div class="subtitle">Count how often a hashtag appears in video titles, descriptions, and tags within a date window.</div>', unsafe_allow_html=True)
st.markdown('<span class="chip">YouTube Data API v3</span> <span class="chip">Hashtag Analytics</span> <span class="chip">CSV Export</span>', unsafe_allow_html=True)
st.write("")

with st.container():
    with st.expander("⚙️ Settings", expanded=True):
        c1, c2, c3, c4 = st.columns([1.8, 1.2, 1.2, 1.2])
        default_key = st.secrets.get("YT_API_KEY", os.getenv("YT_API_KEY", ""))
        api_key = c1.text_input("YouTube API Key", value=default_key, type="password",
                                help="Prefer using Streamlit Secrets (YT_API_KEY) in deployment.")
        hashtag = c2.text_input("Hashtag", value="#chiranjeevi", placeholder="#yourtag")
        period = c3.selectbox("Quick range", ["Last 3 months","Last 6 months","Last 12 months","Custom"], index=1)
        max_pages = c4.slider("Pages (50/videos page)", 1, 50, 10, help="More pages → more coverage (quota usage).")
        
        if period != "Custom":
            months = int(period.split()[1])
            end_dt = datetime.now(timezone.utc)
            start_dt = end_dt - relativedelta(months=months)
        else:
            d1, d2 = st.columns(2)
            start_date = d1.date_input("Start date (UTC)", value=datetime.now(timezone.utc).date() - relativedelta(months=6))
            end_date = d2.date_input("End date (UTC)", value=datetime.now(timezone.utc).date())
            start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
            end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)

        sleep_s = st.slider("Sleep between API pages (seconds)", 0.0, 1.0, 0.0, 0.1, help="Set > 0 if you see rate limits.")

    run = st.button("▶️ Run Analysis", use_container_width=True, type="primary")

if run:
    if not api_key:
        st.error("Please provide your YouTube API key (set YT_API_KEY in Secrets or paste here).")
        st.stop()

    hashtag = normalize_hashtag(hashtag)
    if not hashtag or not hashtag.startswith("#"):
        st.error("Enter a valid hashtag like #chiranjeevi.")
        st.stop()

    published_after = isoformat_z(start_dt)
    published_before = isoformat_z(end_dt)

    with st.spinner("Searching videos..."):
        try:
            rows = search_videos(api_key, hashtag, published_after, published_before, max_pages, sleep_s)
        except RuntimeError as e:
            st.error(str(e))
            st.stop()

    if not rows:
        st.warning("No results found. Try increasing pages or changing date/hashtag.")
        st.stop()

    ids = [r["videoId"] for r in rows]
    with st.spinner("Fetching tags and canonical publish times..."):
        try:
            meta = enrich_with_videos_list(api_key, ids)
        except RuntimeError as e:
            st.error(str(e))
            st.stop()

    df = pd.DataFrame(rows)
    df["tags"] = df["videoId"].map(lambda x: meta.get(x, {}).get("tags", []))
    df["publishedAt"] = pd.to_datetime(df["videoId"].map(lambda x: meta.get(x, {}).get("publishedAt")), errors="coerce", utc=True)
    df = count_hashtag(df, hashtag)

    total_videos = len(df)
    videos_with_hashtag = int(df["has_hashtag"].sum())
    total_mentions = int(df["hashtag_occurrences"].sum())
    unique_channels = df["channelId"].nunique()

    m1, m2, m3, m4 = st.columns(4)
    with m1: st.markdown(f'<div class="card metric-card"><h3>Videos scanned</h3><h2>{total_videos}</h2></div>', unsafe_allow_html=True)
    with m2: st.markdown(f'<div class="card metric-card"><h3>Videos with hashtag</h3><h2>{videos_with_hashtag}</h2></div>', unsafe_allow_html=True)
    with m3: st.markdown(f'<div class="card metric-card"><h3>Total mentions</h3><h2>{total_mentions}</h2></div>', unsafe_allow_html=True)
    with m4: st.markdown(f'<div class="card metric-card"><h3>Unique channels</h3><h2>{unique_channels}</h2></div>', unsafe_allow_html=True)

    st.write("")
    st.subheader("Results")
    view = df.sort_values(["has_hashtag","publishedAt"], ascending=[False, False])[["publishedAt","channelTitle","title","hashtag_occurrences","videoId"]]
    st.dataframe(view, use_container_width=True, height=440)

    if df["publishedAt"].notna().any():
        st.subheader("Weekly hashtag mentions")
        temp = df.copy()
        temp["week"] = temp["publishedAt"].dt.to_period("W").dt.start_time
        weekly = temp.groupby("week")["hashtag_occurrences"].sum().reset_index()
        weekly = weekly.sort_values("week")
        st.line_chart(weekly.set_index("week"))

    st.subheader("Top channels by mentions")
    top_ch = df.groupby("channelTitle")["hashtag_occurrences"].sum().sort_values(ascending=False).head(15)
    st.bar_chart(top_ch)

    csv = df.to_csv(index=False).encode("utf-8")
    st.download_button("💾 Download CSV", data=csv, file_name="hashtag_results.csv", mime="text/csv", use_container_width=True)

    st.markdown('<div class="footer-note">Search uses title/description; exact hashtag matches are verified across title, description, and tags. '
                'Increase "Pages" for broader coverage (YouTube quota applies).</div>', unsafe_allow_html=True)
else:
    st.info("Fill the settings above and click **Run Analysis** to see results.")
