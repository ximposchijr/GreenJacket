import json
import os
from flask import Flask, render_template

app = Flask(__name__)
DATA_FILE = "stats.json"


def load_standings():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("players", []), data.get("updated_at", "")
    return [], ""


@app.route("/")
def index():
    players, updated_at = load_standings()
    leader = players[0] if players else None
    return render_template(
        "index.html",
        players=players,
        leader=leader,
        updated_at=updated_at,
    )


if __name__ == "__main__":
    app.run(debug=True, port=5001)
