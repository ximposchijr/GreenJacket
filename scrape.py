import json
import re
from datetime import datetime, timezone
from io import StringIO
import pandas as pd
import requests
from bs4 import BeautifulSoup

NCHA_TEAMS = {
    "Lawrence": "https://vikings.lawrence.edu/sports/mens-ice-hockey/stats/2026-27",
    "Adrian": "https://adrianbulldogs.com/sports/mens-ice-hockey/stats/2026-27",
    "Aurora": "https://athletics.aurora.edu/sports/mens-ice-hockey/stats/2026-27",
    "Concordia Wisconsin": "https://www.cuwfalcons.com/sports/mens-ice-hockey/stats/2026-27",
    "Dubuque": "https://udspartans.com/sports/mens-ice-hockey/stats/2026-27",
    "Lake Forest": "https://goforesters.com/sports/mens-ice-hockey/stats/2026-27",
    "Marian": "https://sabreathletics.com/sports/mens-ice-hockey/stats/2026-27",
    "MSOE": "https://msoeraiders.com/sports/mens-ice-hockey/stats/2026-27",
    "St. Norbert": "https://athletics.snc.edu/sports/mens-ice-hockey/stats/2026-27",
    "Trine": "https://trinethunder.com/sports/mens-ice-hockey/stats/2026-27",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


def clean_player_name(raw_name):
    text = str(raw_name).strip()
    text = re.sub(r"\s*View Bio.*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\s+", " ", text)
    # Strip leading jersey numbers if present (e.g. "14 Johnson, Ethan 14 Ethan Johnson")
    text = re.sub(r"^#?\d+\s+", "", text)
    # Sidearm often concatenates "Last, First First Last" (or with jersey number in between)
    if "," in text:
        last_part, rest = [p.strip() for p in text.split(",", 1)]
        rest_tokens = rest.split()
        # Keep only the first name token(s) before the repeated First Last appears
        clean_tokens = []
        for tok in rest_tokens:
            if tok == last_part or tok.isdigit():
                break
            clean_tokens.append(tok)
        first_part = " ".join(clean_tokens).strip()
        if first_part:
            return f"{first_part} {last_part}"
    # Fallback if exact half-string duplication occurs without a comma
    words = text.split()
    half = len(words) // 2
    if len(words) >= 2 and len(words) % 2 == 0 and words[:half] == words[half:]:
        return " ".join(words[:half])
    return text


def parse_team_stats(team_name, url):
    candidate_urls = [url]
    if "/mens-ice-hockey/" in url:
        candidate_urls.extend([
            url.replace("/mens-ice-hockey/", "/mhockey/"),
            url.replace("/mens-ice-hockey/", "/mens-hockey/"),
        ])

    resp = None
    for candidate in candidate_urls:
        r = requests.get(candidate, headers=HEADERS, timeout=20)
        if r.status_code == 200 and "sorry.ashx" not in r.url:
            resp = r
            break
    if resp is None:
        r.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    tables = pd.read_html(StringIO(str(soup)))

    skater_df = None
    for df in tables:
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [str(col[-1]).strip() for col in df.columns]
        else:
            df.columns = [str(c).strip() for c in df.columns]

        if "+/-" in df.columns and "Player" in df.columns:
            skater_df = df
            break

    if skater_df is None:
        return []

    skater_df = skater_df[skater_df["Player"].notna()].copy()
    skater_df = skater_df[
        ~skater_df["Player"].astype(str).str.contains("Total|Opponents|Player", case=False, na=False)
    ]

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

    rows = []
    for _, row in skater_df.iterrows():
        rows.append({
            "team": team_name,
            "name": clean_player_name(row["Player"]),
            "gp": int(row["gp"]),
            "g": int(pd.to_numeric(row.get("G", 0), errors="coerce") or 0),
            "a": int(pd.to_numeric(row.get("A", 0), errors="coerce") or 0),
            "tp": int(pd.to_numeric(row.get(tp_col, 0), errors="coerce") or 0),
            "pim": int(row["pim_val"]),
            "plus_minus": int(row["plus_minus"]),
        })
    return rows


def scrape_and_save():
    all_skaters = []
    for team_name, url in NCHA_TEAMS.items():
        try:
            team_rows = parse_team_stats(team_name, url)
            all_skaters.extend(team_rows)
            print(f"Fetched {len(team_rows)} skaters from {team_name}")
        except Exception as exc:
            print(f"Warning: failed to fetch {team_name}: {exc}")

    if not all_skaters:
        raise RuntimeError("No skater data retrieved from any NCHA team.")

    conf_df = pd.DataFrame(all_skaters)
    total_conf_skaters = len(conf_df)

    # Conference-wide Green Jacket rank: #1 = worst (most negative) +/- in the NCHA
    conf_df = conf_df.sort_values(
        by=["plus_minus", "gp"], ascending=[True, False]
    ).reset_index(drop=True)
    # Use min rank so tied +/- values share the same rank (e.g. T-#4)
    conf_df["ncha_worst_rank"] = conf_df["plus_minus"].rank(method="min", ascending=True).astype(int)
    conf_df["ncha_best_rank"] = conf_df["plus_minus"].rank(method="min", ascending=False).astype(int)

    # Filter down to Lawrence players, keeping team rank #1..N
    lu_df = conf_df[conf_df["team"] == "Lawrence"].copy().reset_index(drop=True)

    players = []
    for idx, row in lu_df.iterrows():
        players.append({
            "rank": idx + 1,
            "name": row["name"],
            "gp": int(row["gp"]),
            "g": int(row["g"]),
            "a": int(row["a"]),
            "tp": int(row["tp"]),
            "pim": int(row["pim"]),
            "plus_minus": int(row["plus_minus"]),
            "ncha_worst_rank": int(row["ncha_worst_rank"]),
            "ncha_best_rank": int(row["ncha_best_rank"]),
            "ncha_total": int(total_conf_skaters),
        })

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "ncha_total": int(total_conf_skaters),
        "players": players,
    }

    with open("stats.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    print(f"Saved {len(players)} Lawrence players (ranked out of {total_conf_skaters} NCHA skaters)")


if __name__ == "__main__":
    scrape_and_save()
