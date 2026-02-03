import json
from http.server import HTTPServer, BaseHTTPRequestHandler


def calculate_calories(age, height, weight, gender, activity, goal):
    if gender == "male":
        bmr = 10 * weight + 6.25 * height - 5 * age + 5
    else:
        bmr = 10 * weight + 6.25 * height - 5 * age - 161

    factors = {
        "sedentary": 1.2,
        "moderate": 1.55,
        "active": 1.725
    }

    calories = bmr * factors.get(activity, 1.55)

    if goal == "weight_loss":
        calories -= 300
    elif goal == "weight_gain":
        calories += 300

    return int(calories)


class Handler(BaseHTTPRequestHandler):

    def _set_headers(self, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_OPTIONS(self):
        self._set_headers(200)

    def do_GET(self):
        self._set_headers(200)
        self.wfile.write(json.dumps({
            "status": "Backend is running. Use POST /diet-plan"
        }).encode())

    def do_POST(self):
        if self.path != "/diet-plan":
            self._set_headers(404)
            self.wfile.write(json.dumps({"error": "Not found"}).encode())
            return

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)

        data = json.loads(body)

        calories = calculate_calories(
            data["age"],
            data["height_cm"],
            data["weight_kg"],
            data["gender"],
            data["activity_level"],
            data["goal"]
        )

        response = {
            "calories": calories,
            "breakfast": "Oats with fruits",
            "lunch": "Rice, dal and vegetables",
            "dinner": "Roti and sabzi",
            "snacks": "Fruits and nuts",
            "explanation": "Calories are calculated using BMR and activity level."
        }

        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode())


print("Backend running at http://localhost:8000")
HTTPServer(("localhost", 8000), Handler).serve_forever()