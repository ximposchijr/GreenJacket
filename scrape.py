import json
import re
from datetime import datetime, timezone
from io import StringIO
import pandas as pd
import requests
from bs4 import BeautifulSoup

# Official Lawrence Vikings / NCHA Sidearm Sports stats feed (2026-27 season)
STATS_URL = "https://vikings.lawrence.edu/sports/mens-ice-hockey/stats/2026-27"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


def clean_player_name(raw_name):
    text = str(raw_name).strip()
    # Sidearm often formats names as "Last, First View Bio" or repeats the name
    text = re.sub(r"\s*View Bio.*$", "", text, flags=re.IGNORECASE).strip()
    # Convert "Last, First" to "First Last" if comma-separated
    if "," in text:
        parts = [p.strip() for p in text.split(",", 1)]
        if len(parts) == 2 and parts[1]:
            text = f"{parts[1]} {parts[0]}"
    # Collapse duplicate whitespace
    return re.sub(r"\s+", " ", text)


def scrape_and_save():
    response = requests.get(STATS_URL, headers=HEADERS, timeout=20)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    tables = pd.read_html(StringIO(str(soup)))

    skater_df = None
    for df in tables:
        # Flatten multi-index headers if Sidearm groups columns (e.g. Scoring / Penalties)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [str(col[-1]).strip() for col in df.columns]
        else:
            df.columns = [str(c).strip() for c in df.columns]

        if "+/-" in df.columns and "Player" in df.columns:
            skater_df = df
            break

    if skater_df is None:
        raise RuntimeError("Could not find individual skater stats table on page.")

    # Remove summary/total rows and blank rows
    skater_df = skater_df[skater_df["Player"].notna()].copy()
    skater_df = skater_df[
        ~skater_df["Player"].astype(str).str.contains("Total|Opponents|Player", case=False, na=False)
    ]

    # Sidearm penalty column is sometimes labeled "PEN-MIN" (e.g., "4-8") or "PIM"
    if "PIM" in skater_df.columns:
        skater_df["pim_val"] = pd.to_numeric(skater_df["PIM"], errors="coerce").fillna(0).astype(int)
    elif "PEN-MIN" in skater_df.columns:
        skater_df["pim_val"] = (
            skater_df["PEN-MIN"]
            .astype(str)
            .str.split("-")
            .str[-1]
            .apply(lambda x: pd.to_numeric(x, errors="coerce"))
            .fillna(0)
            .astype(int)
        )
    else:
        skater_df["pim_val"] = 0

    tp_col = "PTS" if "PTS" in skater_df.columns else "TP"

    skater_df["plus_minus"] = pd.to_numeric(skater_df["+/-"], errors="coerce")
    skater_df["gp"] = pd.to_numeric(skater_df["GP"], errors="coerce").fillna(0).astype(int)
    skater_df = skater_df.dropna(subset=["plus_minus"])
    skater_df["plus_minus"] = skater_df["plus_minus"].astype(int)

    # Sort ascending so worst (most negative) +/- is #1; tie-break by more GP
    skater_df = skater_df.sort_values(
        by=["plus_minus", "gp"], ascending=[True, False]
    ).reset_index(drop=True)

    players = []
    for idx, row in skater_df.iterrows():
        players.append({
            "rank": idx + 1,
            "name": clean_player_name(row["Player"]),
            "gp": int(row["gp"]),
            "g": int(pd.to_numeric(row.get("G", 0), errors="coerce") or 0),
            "a": int(pd.to_numeric(row.get("A", 0), errors="coerce") or 0),
            "tp": int(pd.to_numeric(row.get(tp_col, 0), errors="coerce") or 0),
            "pim": int(row["pim_val"]),
            "plus_minus": int(row["plus_minus"]),
        })

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "players": players,
    }

    with open("stats.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    print(f"Saved {len(players)} players from official NCHA/Vikings stats to stats.json")


if __name__ == "__main__":
    scrape_and_save()
