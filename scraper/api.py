from flask import Flask, request, jsonify
from scraper import ecampus

app = Flask(__name__)

@app.post("/rescrape")
def rescrape():
    data = request.get_json(force=True)

    term = data.get("term", "SP")
    year = int(data.get("year", 2022))
    subject = data.get("subject", "CSC")
    course_number = data.get("course_number", "201")
    course_filter = data.get("course_filter", "exact")

    try:
        ecampus.main(
            term=term,
            year=year,
            subject=subject,
            course_number=course_number,
            course_filter=course_filter,
            fetch_details=True,
            next_sems=0,
        )
        return jsonify({
            "status": "ok",
            "message": f"Triggered re-scrape for {subject} {course_number} {term} {year}"
        })
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)