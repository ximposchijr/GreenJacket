import time
from io import StringIO
import pandas as pd
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
from flask import Flask, render_template

app = Flask(__name__)

TEAM_STATS_URL = "https://www.eliteprospects.com/team/4712/lawrence-univ/stats/2026-2027"
CACHE_TTL = 3600  # Refresh data once per hour
_cache = {"timestamp": 0, "players": []}


def fetch_green_jacket_standings():
    now = time.time()
    if _cache["players"] and (now - _cache["timestamp"] < CACHE_TTL):
        return _cache["players"]

    # Impersonate a real Chrome browser TLS fingerprint to bypass 403 blocks
    response = cffi_requests.get(
        TEAM_STATS_URL,
        impersonate="chrome",
        timeout=20,
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    # Locate the skater stats table (contains GP, G, A, TP, PIM, +/-)
    tables = pd.read_html(StringIO(str(soup)))
    skater_df = None
    for df in tables:
        cols = [str(c).strip() for c in df.columns]
        if "+/-" in cols and "Player" in cols:
            skater_df = df
            break

    if skater_df is None:
        return []

    # Clean up rows (remove repeated header rows or summary totals)
    skater_df = skater_df[skater_df["Player"].notna()].copy()
    skater_df = skater_df[~skater_df["Player"].str.contains("Total|Player", na=False)]

    # Convert +/- and GP to numeric values; drop players without a recorded +/-
    skater_df["plus_minus"] = pd.to_numeric(skater_df["+/-"], errors="coerce")
    skater_df["gp"] = pd.to_numeric(skater_df["GP"], errors="coerce").fillna(0).astype(int)
    skater_df = skater_df.dropna(subset=["plus_minus"])
    skater_df["plus_minus"] = skater_df["plus_minus"].astype(int)

    # Sort ascending so the worst (most negative) +/- is #1
    skater_df = skater_df.sort_values(
        by=["plus_minus", "gp"], ascending=[True, False]
    ).reset_index(drop=True)

    players = []
    for idx, row in skater_df.iterrows():
        players.append({
            "rank": idx + 1,
            "name": str(row["Player"]).strip(),
            "gp": row["gp"],
            "g": row.get("G", 0),
            "a": row.get("A", 0),
            "tp": row.get("TP", 0),
            "pim": row.get("PIM", 0),
            "plus_minus": row["plus_minus"],
        })

    _cache["players"] = players
    _cache["timestamp"] = now
    return players


@app.route("/")
def index():
    players = fetch_green_jacket_standings()
    leader = players[0] if players else None
    return render_template("index.html", players=players, leader=leader)


if __name__ == "__main__":
    app.run(debug=True, port=5001)
