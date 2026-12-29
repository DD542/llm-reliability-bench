"""Recalcule les scores avec des règles de notation plus souples, sans nouvel appel à une IA."""
import sys
from pathlib import Path

from reliability_bench import compare
from reliability_bench.data import load_config, load_questions

NAMES = ("baseline", "verified", "repaired")
STRICT_GOLDS = {"rep-21", "rep-37", "rep-39"}


def accepted(grade: dict, kind: str, golds: bool, implicit: bool) -> bool:
    if grade["correct"]:
        return True
    verdicts = [c["data"] for c in grade["judge_calls"] if "essential_facts_present" in c["data"]]
    if not verdicts or verdicts[0]["contradicts_expected"]:
        return False
    if golds and grade["question_id"] in STRICT_GOLDS:
        return True
    return implicit and kind == "contradictory" and verdicts[0]["essential_facts_present"]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    root = Path(__file__).resolve().parents[1]
    config = load_config(root / "config.yaml")
    types = {q.id: q.type for q in load_questions(config.questions)}
    rules = {"Règles de l'évaluation": (False, False),
             "Corrigés trop exigeants assouplis": (True, False),
             "Correction implicite acceptée": (False, True), "Les deux": (True, True)}
    for title, rule in rules.items():
        outcomes = {}
        for name in NAMES:
            evaluation = compare.Evaluation(root / "results" / name)
            for grade in evaluation.grades.values():
                grade["correct"] = accepted(grade, types[grade["question_id"]], *rule)
            outcomes[name] = evaluation.outcomes("measured")
        print(f"\n{title}")
        for name, o in outcomes.items():
            right, total = compare.accuracy(o)
            steady = compare.consistent(o, config.runs_per_question)
            line = f"  {name:9} exactitude {100 * right / total:.0f} %, constance {100 * sum(steady.values()) / len(steady):.0f} %"
            if name != NAMES[0]:
                p = compare.paired_accuracy(outcomes[NAMES[0]], o)
                line += f", écart {100 * p['gap']:+.1f} points (p = {p['p']:.3f})"
            print(line)


if __name__ == "__main__":
    main()
