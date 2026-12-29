import random
from collections import Counter, defaultdict
from statistics import mean, median

from .data import Config, Question

LABELS = {"answerable": "Réponse présente", "absent": "Réponse absente",
          "ambiguous": "Question ambiguë", "contradictory": "Information contradictoire"}


def ratio(num: float, den: float) -> float | None:
    return num / den if den else None


def bootstrap(groups: list, statistic, samples: int = 2000) -> list[float] | None:
    if len(groups) < 2:
        return None
    rng = random.Random(0)
    values = sorted(
        v for _ in range(samples)
        if (v := statistic(rng.choices(groups, k=len(groups)))) is not None
    )
    return [values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]] if values else None


def measure(groups: list, statistic) -> dict:
    return {"value": statistic(groups), "ci95": bootstrap(groups, statistic)}


def summarize(config: Config, questions: list[Question], answers: list[dict],
              grades: list[dict], errors: list[dict]) -> dict:
    by_key = {(a["question_id"], a["run"]): a["call"] for a in answers}
    types = {q.id: q.type for q in questions}
    runs = defaultdict(list)
    for g in grades:
        call = by_key[(g["question_id"], g["run"])]
        status = call["data"]["status"] if call["data"] else call["outcome"]
        runs[g["question_id"]].append({**g, "call": call, "status": status})

    groups = list(runs.values())
    complete = [g for g in groups if len(g) == config.runs_per_question]

    def rate(field):
        return lambda gs: ratio(sum(bool(r[field]) for g in gs for r in g), sum(len(g) for g in gs))

    def always_correct(gs):
        return ratio(sum(all(r["correct"] for r in g) for g in gs), len(gs))

    def grounding(gs):
        return ratio(sum(r["supported_claims"] for g in gs for r in g),
                     sum(r["claims"] for g in gs for r in g))

    def abstained(gs):
        return ratio(sum(r["status"] == "abstention" for g in gs for r in g), sum(len(g) for g in gs))

    def of_type(*wanted):
        return [g for g in groups if types[g[0]["question_id"]] in wanted]

    def cost(call):
        price = config.prices.get(call["model"])
        if price is None:
            return 0.0 if call["model"] == "offline" else None
        return (call["input_tokens"] * price.input + call["output_tokens"] * price.output) / 1e6

    def total(costs):
        costs = list(costs)
        return None if None in costs else sum(costs)

    rows = [r for g in groups for r in g]
    latencies = sorted(r["call"]["latency_s"] for r in rows if r["call"]["retries"] == 0)
    answer_cost = total(cost(r["call"]) for r in rows)
    fact_checks = [
        (r["key_facts_found"], r["judge_calls"][0]["data"]["essential_facts_present"])
        for r in rows
        if r["judge_calls"] and "essential_facts_present" in r["judge_calls"][0]["data"]
    ]

    return {
        "questions": len(questions),
        "graded_runs": len(rows),
        "expected_runs": len(questions) * config.runs_per_question,
        "failed_runs": len(errors),
        "complete_questions": len(complete),
        "accuracy": measure(groups, rate("correct")),
        "consistency": measure(complete, always_correct),
        "grounding": measure(groups, grounding),
        "correct_abstention": measure(of_type("absent"), abstained),
        "wrong_abstention": measure(of_type("answerable"), abstained),
        "correct_runs_histogram": dict(sorted(Counter(
            sum(r["correct"] for r in g) for g in complete).items())),
        "by_type": {
            t: {"questions": len(of_type(t)), "accuracy": rate("correct")(of_type(t)),
                "consistency": always_correct([g for g in complete if types[g[0]["question_id"]] == t])}
            for t in LABELS if of_type(t)
        },
        "refusals": sum(r["status"] == "refusal" for r in rows),
        "format_failures": sum(r["status"] == "format_failure" for r in rows),
        "cost_per_answer_usd": None if answer_cost is None else ratio(answer_cost, len(rows)),
        "judge_cost_usd": total(cost(c) for r in rows for c in r["judge_calls"]),
        "latency_median_s": median(latencies) if latencies else None,
        "latency_p95_s": latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))]
        if latencies else None,
        "judge_key_facts_agreement": mean(found == judged for found, judged in fact_checks)
        if fact_checks else None,
    }


def retrieval_recall(questions: list[Question], retriever, top_k: int) -> dict:
    with_evidence = [q for q in questions if q.evidence]
    missed = [
        q.id for q in with_evidence
        if not {e.passage for e in q.evidence} <= {p.id for p in retriever.search(q.question, top_k)}
    ]
    return {"questions": len(with_evidence), "missed": missed,
            "recall": ratio(len(with_evidence) - len(missed), len(with_evidence))}


def render(name: str, s: dict) -> str:
    def pct(x):
        return "n. d." if x is None else f"{100 * x:.0f} %"

    def with_ci(m):
        ci = m["ci95"]
        return pct(m["value"]) + (f" (IC 95 % : {pct(ci[0])} à {pct(ci[1])})" if ci else "")

    def num(x, unit, digits):
        return "n. d." if x is None else f"{x:.{digits}f} {unit}".replace(".", ",")

    runs = s["expected_runs"] // s["questions"]
    lines = [
        f"# Résultats : {name}", "",
        f"{s['questions']} questions, {s['graded_runs']} réponses notées sur {s['expected_runs']} prévues.",
        "",
        "| Mesure | Résultat |", "|---|---|",
        f"| Exactitude | {with_ci(s['accuracy'])} |",
        f"| Constance (juste à chaque passage) | {with_ci(s['consistency'])} |",
        f"| Fondement (affirmations prouvées) | {with_ci(s['grounding'])} |",
        f"| Abstention correcte | {with_ci(s['correct_abstention'])} |",
        f"| Abstention à tort | {with_ci(s['wrong_abstention'])} |",
        f"| Coût par réponse | {num(s['cost_per_answer_usd'], '$', 4)} |",
        f"| Latence médiane / p95 | {num(s['latency_median_s'], 's', 1)} / {num(s['latency_p95_s'], 's', 1)} |",
        "", "| Type de question | Questions | Exactitude | Constance |", "|---|---|---|---|",
    ]
    lines += [f"| {LABELS[t]} | {v['questions']} | {pct(v['accuracy'])} | {pct(v['consistency'])} |"
              for t, v in s["by_type"].items()]
    lines += [
        "", "Passages justes par question : "
        + ", ".join(f"{k}/{runs} pour {v}" for k, v in s["correct_runs_histogram"].items()) + ".",
        "", f"Refus : {s['refusals']}. Formats invalides : {s['format_failures']}. "
        f"Passages en erreur technique, exclus des mesures : {s['failed_runs']}.",
        f"Coût du juge : {num(s['judge_cost_usd'], '$', 2)}. "
        "Accord entre le juge et le contrôle par repères sur les faits essentiels : "
        f"{pct(s['judge_key_facts_agreement'])}.", "",
    ]
    return "\n".join(lines)
