import sqlite3
import re
from pathlib import Path
from contextlib import closing

SHOP_PATH = Path(__file__).resolve().parent.parent / "shop"
DB_PATH = SHOP_PATH / "shop.db"
TODAY = "2026-12-15"


def connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db


def get_orders(email: str):
    if not email.strip():
        raise ValueError("Необходимо указать email")

    with closing(connect()) as db:
        rows = db.execute("""
            SELECT o.id, c.title AS course, c.start_date,
                   o.amount, o.status, o.created_at, o.progress_pct
            FROM orders o
            JOIN customers u ON o.customer_id = u.id
            JOIN courses c ON o.course_id = c.id
            WHERE u.email = ?
            ORDER BY o.id
        """, (email.strip().lower(),)).fetchall()

        return [dict(row) for row in rows]


def find_order(db, email, order_id):
    if not email.strip():
        return None

    row = db.execute("""
        SELECT o.id, c.title AS course, c.start_date,
               o.amount, o.status, o.created_at, o.progress_pct
        FROM orders o
        JOIN customers u ON o.customer_id = u.id
        JOIN courses c ON o.course_id = c.id
        WHERE u.email = ? AND o.id = ?
    """, (email.strip().lower(), order_id.strip().upper())).fetchone()

    return dict(row) if row else None


def get_order(email: str, order_id: str):
    with closing(connect()) as db:
        return find_order(db, email, order_id)


def refund_order(email: str, order_id: str,
                 reason: str = "По запросу покупателя",
                 confirmed: bool = False):

    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        order = find_order(db, email, order_id)

        if not order:
            return {"status": "not_found"}

        if order["status"] == "refunded":
            return {"status": "already_refunded"}

        if order["status"] != "paid":
            return {"status": "not_paid"}

        eligible = (
            order["start_date"] > TODAY
            or (
                order["created_at"] >= "2026-12-01"
                and order["progress_pct"] < 30
            )
        )

        if not eligible:
            return {"status": "not_eligible"}

        if not confirmed:
            return {
                "status": "confirmation_required",
                "order_id": order["id"],
                "amount": order["amount"]
            }

        db.execute("""
            INSERT INTO refunds
                (order_id, amount, created_at, reason)
            VALUES (?, ?, ?, ?)
        """, (order["id"], order["amount"], TODAY, reason))

        db.execute("""
            UPDATE orders
            SET status = 'refunded'
            WHERE id = ?
        """, (order["id"],))

        return {
            "status": "refunded",
            "order_id": order["id"],
            "amount": order["amount"]
        }


def issue_certificate(email: str, order_id: str,
                      confirmed: bool = False):

    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        order = find_order(db, email, order_id)

        if not order:
            return {"status": "not_found"}

        existing = db.execute("""
            SELECT created_at
            FROM certificates
            WHERE order_id = ?
        """, (order["id"],)).fetchone()

        if existing:
            return {
                "status": "already_issued",
                "created_at": existing["created_at"]
            }

        if order["status"] != "paid":
            return {"status": "not_paid"}

        if order["progress_pct"] < 80:
            return {"status": "not_eligible"}

        if not confirmed:
            return {
                "status": "confirmation_required",
                "order_id": order["id"]
            }

        db.execute("""
            INSERT INTO certificates (order_id, created_at)
            VALUES (?, ?)
        """, (order["id"], TODAY))

        return {
            "status": "issued",
            "order_id": order["id"],
            "created_at": TODAY
        }


def words(text):
    return {
        word[:4]
        for word in re.findall(r"\w+", text.lower())
        if len(word) >= 4
    }


def search_documents(query: str):
    results = []
    query_words = words(query)

    for filename in ["rules.md", "courses.md"]:
        document = (SHOP_PATH / filename).read_text(
            encoding="utf-8"
        )

        sections = re.split(r"(?m)(?=^## )", document)

        for section in sections:
            if not section.strip():
                continue

            score = len(query_words & words(section))

            if score > 0:
                results.append({
                    "source": filename,
                    "text": section.strip(),
                    "score": score
                })

    results.sort(key=lambda item: item["score"], reverse=True)
    return results[:3]