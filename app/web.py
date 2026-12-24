import json
import re
import time
import uuid
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler

from app import agent, tools

PENDING = {}
EMAIL_PATTERN = r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}"


def ask(data):
    question = data["question"].strip()
    email = data.get("email", "").strip().lower()

    if email and not re.fullmatch(EMAIL_PATTERN, email):
        return {"answer": "Укажите корректный email."}

    if email:
        question = f"Мой email {email}. {question}"

    emails = set(re.findall(EMAIL_PATTERN, question.lower()))
    proposal = {}

    def capture_confirmation(name, details):
        if len(emails) == 1 and not proposal:
            proposal.update({
                "name": name,
                "email": next(iter(emails)),
                "details": details
            })

        # База пока не изменяется.
        return False

    result = agent.run_agent(question, capture_confirmation)

    if proposal and result["status"] == "completed":
        token = uuid.uuid4().hex
        proposal["expires"] = time.monotonic() + 300
        PENDING[token] = proposal

        result["answer"] = "Для выполнения операции требуется подтверждение."

        result["confirmation"] = {
            "token": token,
            "name": proposal["name"],
            "email": proposal["email"],
            **proposal["details"]
        }

    return result


def confirm(data):
    action = PENDING.pop(data["token"], None)

    if not action or time.monotonic() > action["expires"]:
        return {"answer": "Запрос подтверждения истёк."}

    if data.get("approved") is not True:
        return {"answer": "Действие отменено."}

    functions = {
        "refund_order": tools.refund_order,
        "issue_certificate": tools.issue_certificate
    }

    name = action["name"]
    function = functions[name]
    email = action["email"]
    order_id = action["details"]["order_id"]

    preview = function(email, order_id)

    if preview["status"] != "confirmation_required":
        return {
            "answer": agent.verified_answer(name, preview)
        }

    if preview.get("amount") != action["details"].get("amount"):
        return {
            "answer": "Условия изменились. Повторите запрос."
        }

    result = function(email, order_id, confirmed=True)

    return {
        "answer": agent.verified_answer(name, result)
    }


class Handler(BaseHTTPRequestHandler):

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/":
            page = Path(__file__).with_name("web.html").read_bytes()

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.send_error(415)
            return

        origin = self.headers.get("Origin")

        if origin and origin not in [
            "http://localhost:8002",
            "http://127.0.0.1:8002"
        ]:
            self.send_error(403)
            return

        try:
            length = int(self.headers["Content-Length"])
            data = json.loads(self.rfile.read(length))

            if self.path == "/ask":
                self.send_json(ask(data))

            elif self.path == "/confirm":
                self.send_json(confirm(data))

            else:
                self.send_error(404)

        except Exception as error:
            self.send_json({"answer": str(error)}, 500)


if __name__ == "__main__":
    print("Веб-чат: http://localhost:8002")
    HTTPServer(("127.0.0.1", 8002), Handler).serve_forever()