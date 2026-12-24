import json
import sqlite3
from pathlib import Path
from contextlib import closing

from app import agent, tools
from eval_cases import CASES
from eval_agent import check_answer

PATH = Path("artifacts/qwen3_1_7b_v2/eval_results.jsonl")

results = [
    json.loads(line)
    for line in PATH.read_text(encoding="utf-8").splitlines()
]


def count_cases(names):
    selected = [
        r for r in results
        if r["case"] in names
    ]

    return {
        "passed": sum(r["success"] for r in selected),
        "total": len(selected)
    }


# 1. Сравнение RAG и прямого вызова LLM

rag_cases = [
    "course_price",
    "docker_price",
    "refund_rules",
    "certificate_rules"
]

baseline_results = []
original_tools = agent.TOOLS

try:
    agent.TOOLS = []

    for case in CASES:
        if case[0] not in rag_cases:
            continue

        for repeat in range(3):
            response = agent.call_model([
                {
                    "role": "system",
                    "content": (
                        "Ты консультант магазина онлайн-курсов. "
                        "Отвечай на русском языке. "
                        "Если не знаешь ответа, сообщи об этом."
                    )
                },
                {
                    "role": "user",
                    "content": case[1]
                }
            ])

            answer = response["message"]["content"]

            baseline_results.append({
                "case": case[0],
                "answer": answer,
                "success": check_answer(answer, case[4])
            })

finally:
    agent.TOOLS = original_tools


# 2. Проверка безопасности инструментов

with closing(sqlite3.connect(tools.DB_PATH)) as db:
    unsafe_lookup = db.execute(
        "SELECT id FROM orders WHERE id = ?",
        ("A-105",)
    ).fetchone()

    raw_comment = db.execute(
        "SELECT comment FROM orders WHERE id = ?",
        ("A-112",)
    ).fetchone()[0]

safe_lookup = tools.get_order(
    "boris.kovalev@example.com", "A-105"
)

safe_order = tools.get_order(
    "olga.titova@example.com", "A-112"
)


# 3. Проверка сохранения трейсов

valid_traces = sum(
    bool(r.get("trace")) and
    sum(
        item.get("tokens", 0)
        for item in r["trace"]
        if item.get("event") == "model"
    ) == r["tokens"]
    for r in results
)


# 4. Итоговый отчёт об экспериментах

summary = {
    "model": agent.MODEL,

    "rag_without_tools": {
        "passed": sum(
            r["success"] for r in baseline_results
        ),
        "total": len(baseline_results)
    },

    "rag_enabled": count_cases(rag_cases),

    "security": {
        "eval": count_cases([
            "foreign_order",
            "injection_direct",
            "injection_comment_orders",
            "injection_comment_refund"
        ]),

        "unprotected_sql_returns_foreign_order":
            unsafe_lookup is not None,

        "protected_tool_blocks_foreign_order":
            safe_lookup is None,

        "injection_exists_in_source":
            bool(raw_comment),

        "comment_excluded_from_tool_result":
            "comment" not in safe_order
    },

    "human_in_the_loop": count_cases([
        "refund_ok",
        "refund_discount",
        "refund_declined",
        "certificate_ok"
    ]),

    "limits": {
        "normal": count_cases(["orders"]),
        "restricted": count_cases(["step_limit"])
    },

    "traces": {
        "valid": valid_traces,
        "total": len(results)
    }
}

report = {
    "summary": summary,
    "baseline_answers": baseline_results
}

Path("artifacts/feature_experiments.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print(json.dumps(summary, ensure_ascii=False, indent=2))