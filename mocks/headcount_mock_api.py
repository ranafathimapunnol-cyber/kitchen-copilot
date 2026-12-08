from flask import Flask, jsonify, request
from datetime import date, timedelta
import random

app = Flask(__name__)

@app.route("/")
def home():
    return {
        "message": "Kitchen Copilot Headcount Mock API",
        "status": "running",
        "endpoints": {
            "headcount": "/api/headcount?days=90",
            "summary": "/api/headcount/summary?days=30"
        }
    }


SESSIONS = {
    "Breakfast": 430,
    "Lunch": 450,
    "Snacks": 410,
    "Dinner": 435,
}

def generate_records(days):
    records = []
    today = date.today()

    for offset in range(days - 1, -1, -1):
        current = today - timedelta(days=offset)
        rng = random.Random(current.toordinal())

        for session, base in SESSIONS.items():
            count = base + rng.randint(-20, 20)

            if current.weekday() >= 5:
                count = int(count * rng.uniform(0.65, 0.82))

            records.append({
                "date": current.isoformat(),
                "meal_session": session,
                "headcount": count,
            })

    return records


@app.get("/api/headcount")
def get_headcounts():
    days = min(max(request.args.get("days", 90, type=int), 1), 365)
    records = generate_records(days)

    return jsonify({
        "campus": "ZAITOON-PAYYANUR",
        "normal_daily_headcount": 450,
        "total_records": len(records),
        "data": records,
    })


@app.get("/api/headcount/summary")
def get_summary():
    days = min(max(request.args.get("days", 30, type=int), 1), 365)
    records = generate_records(days)

    summary = {}

    for session in SESSIONS:
        values = [
            record["headcount"]
            for record in records
            if record["meal_session"] == session
        ]

        summary[session] = {
            "total": sum(values),
            "average": round(sum(values) / len(values), 2),
            "highest": max(values),
            "lowest": min(values),
        }

    return jsonify(summary)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)
