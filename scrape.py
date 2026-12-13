import json
from datetime import datetime, timezone
from io import StringIO
import pandas as pd
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests

TEAM_STATS_URL = "https://www.eliteprospects.com/team/4712/lawrence-univ/stats/2026-2027"


def scrape_and_save():
    response = cffi_requests.get(
        TEAM_STATS_URL,
        impersonate="chrome",
        timeout=25,
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    tables = pd.read_html(StringIO(str(soup)))
    skater_df = None
    for df in tables:
        cols = [str(c).strip() for c in df.columns]
        if "+/-" in cols and "Player" in cols:
            skater_df = df
            break

    if skater_df is None:
        raise RuntimeError("Could not find skater stats table on page.")

    skater_df = skater_df[skater_df["Player"].notna()].copy()
    skater_df = skater_df[~skater_df["Player"].str.contains("Total|Player", na=False)]

    skater_df["plus_minus"] = pd.to_numeric(skater_df["+/-"], errors="coerce")
    skater_df["gp"] = pd.to_numeric(skater_df["GP"], errors="coerce").fillna(0).astype(int)
    skater_df = skater_df.dropna(subset=["plus_minus"])
    skater_df["plus_minus"] = skater_df["plus_minus"].astype(int)

    skater_df = skater_df.sort_values(
        by=["plus_minus", "gp"], ascending=[True, False]
    ).reset_index(drop=True)

    players = []
    for idx, row in skater_df.iterrows():
        players.append({
            "rank": idx + 1,
            "name": str(row["Player"]).strip(),
            "gp": int(row["gp"]),
            "g": int(pd.to_numeric(row.get("G", 0), errors="coerce") or 0),
            "a": int(pd.to_numeric(row.get("A", 0), errors="coerce") or 0),
            "tp": int(pd.to_numeric(row.get("TP", 0), errors="coerce") or 0),
            "pim": int(pd.to_numeric(row.get("PIM", 0), errors="coerce") or 0),
            "plus_minus": int(row["plus_minus"]),
        })

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "players": players,
    }

    with open("stats.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    print(f"Saved {len(players)} players to stats.json")


if __name__ == "__main__":
    scrape_and_save()
