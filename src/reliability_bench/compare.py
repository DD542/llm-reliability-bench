import json
import random
from math import comb
from pathlib import Path

from .assistant import AssistantOutput, displayed_text
from .data import Config, Question, contains_key_facts, read_jsonl

SAMPLES = 10_000
SCENARIOS = {
    "measured": "Mesure principale",
    "strict": "Réponses jamais terminées comptées en échec",
    "usable": "Sans les formats invalides",
}


class Evaluation:
    def __init__(self, folder: Path):
        self.name = folder.name
        self.manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        self.calls = {(r["question_id"], r["run"]): r["call"]
                      for r in read_jsonl(folder / "answers.jsonl")}
        self.grades = {(r["question_id"], r["run"]): r for r in read_jsonl(folder / "grades.jsonl")}
        self.unfinished = {
            (e["question_id"], e["run"])
            for path in folder.glob("errors*.jsonl")
            for e in read_jsonl(path)
            if "output_parse_failed" in e["error"]
        }
        self.invalid = {k for k in self.grades if self.calls[k]["outcome"] == "format_failure"}

    def outcomes(self, scenario: str) -> dict[str, list[bool]]:
        by_question: dict[str, list[bool]] = {}
        for key, grade in sorted(self.grades.items()):
            if scenario == "usable" and key in self.invalid:
                continue
            correct = grade["correct"] and not (scenario == "strict" and key in self.unfinished)
            by_question.setdefault(key[0], []).append(correct)
        return by_question


def check_comparable(evaluations: list[Evaluation]) -> None:
    def setup(e):
        return {k: v for k, v in e.manifest.items() if k != "variant"}

    if any(setup(e) != setup(evaluations[0]) for e in evaluations[1:]):
        raise ValueError("ces évaluations n'ont pas la même configuration, elles ne se comparent pas.")


def accuracy(outcomes: dict[str, list[bool]]) -> tuple[int, int]:
    runs = [r for rows in outcomes.values() for r in rows]
    return sum(runs), len(runs)


def consistent(outcomes: dict[str, list[bool]], runs: int | None) -> dict[str, bool]:
    return {q: all(rows) for q, rows in outcomes.items() if runs is None or len(rows) == runs}


def paired_accuracy(before: dict, after: dict) -> dict:
    """Écart moyen par question, avec un test par permutation des signes."""
    gaps = [sum(after[q]) / len(after[q]) - sum(before[q]) / len(before[q])
            for q in sorted(before.keys() & after.keys())]
    rng, n = random.Random(0), len(gaps)
    means = sorted(sum(rng.choices(gaps, k=n)) / n for _ in range(SAMPLES))
    observed = abs(sum(gaps)) - 1e-9
    extreme = sum(abs(sum(g * rng.choice((-1, 1)) for g in gaps)) >= observed
                  for _ in range(SAMPLES))
    return {"gap": sum(gaps) / n, "p": (extreme + 1) / (SAMPLES + 1),
            "ci95": [means[int(0.025 * SAMPLES)], means[int(0.975 * SAMPLES) - 1]]}


def paired_consistency(before: dict[str, bool], after: dict[str, bool]) -> dict:
    """Test exact de McNemar sur les questions dont la constance change."""
    shared = before.keys() & after.keys()
    gained = sum(after[q] and not before[q] for q in shared)
    lost = sum(before[q] and not after[q] for q in shared)
    n = gained + lost
    tail = sum(comb(n, i) for i in range(min(gained, lost) + 1)) / 2**n
    return {"gained": gained, "lost": lost, "p": min(1.0, 2 * tail)}


def review_effect(evaluation: Evaluation, questions: dict[str, Question]) -> dict | None:
    """Ce que la relecture change dans le texte affiché, par rapport au brouillon."""
    reviewed = changed = lost_facts = 0
    for (question_id, _), call in evaluation.calls.items():
        if call["outcome"] != "ok" or not call["draft"]:
            continue
        draft, final = (displayed_text(AssistantOutput.model_validate(d))
                        for d in (call["draft"], call["data"]))
        reviewed += 1
        changed += draft != final
        facts = questions[question_id].key_facts
        lost_facts += bool(facts) and contains_key_facts(draft, facts) \
            and not contains_key_facts(final, facts)
    return {"reviewed": reviewed, "changed": changed, "lost_facts": lost_facts} if reviewed else None


def render(config: Config, questions: list[Question], evaluations: list[Evaluation]) -> str:
    def pct(num, den):
        return f"{100 * num / den:.0f} % ({num}/{den})"

    def points(x):
        return f"{100 * x:+.1f}".replace(".", ",")

    def p_value(p):
        return "< 0,001" if p < 0.001 else f"{p:.3f}".replace(".", ",")

    lines = ["# Comparaison des versions", "",
             "Fichier produit par `reliability-bench compare` à partir des réponses et des notes brutes.", "",
             "| Version | Réponses notées | Formats invalides | Réponses jamais terminées, relancées |",
             "|---|---|---|---|"]
    lines += [f"| `{e.name}` | {len(e.grades)} | {len(e.invalid)} | {len(e.unfinished)} |"
              for e in evaluations]

    for scenario, title in SCENARIOS.items():
        results = [(e, e.outcomes(scenario)) for e in evaluations]
        needed = None if scenario == "usable" else config.runs_per_question
        steady = {e.name: consistent(o, needed) for e, o in results}
        lines += ["", f"## {title}", "", "| Version | Exactitude | Constance |", "|---|---|---|"]
        lines += [f"| `{e.name}` | {pct(*accuracy(o))} | "
                  f"{pct(sum(steady[e.name].values()), len(steady[e.name]))} |" for e, o in results]
        lines += ["", "| Écart par question | Exactitude, en points (IC 95 %) | p | "
                  "Questions devenues constantes / perdues | p |", "|---|---|---|---|---|"]
        for i, (before, x) in enumerate(results):
            for after, y in results[i + 1:]:
                a = paired_accuracy(x, y)
                c = paired_consistency(steady[before.name], steady[after.name])
                low, high = map(points, a["ci95"])
                lines.append(f"| `{before.name}` → `{after.name}` | {points(a['gap'])} ({low} à {high}) | "
                             f"{p_value(a['p'])} | +{c['gained']} / -{c['lost']} | {p_value(c['p'])} |")

    by_id = {q.id: q for q in questions}
    effects = [(e, effect) for e in evaluations if (effect := review_effect(e, by_id))]
    if effects:
        lines += ["", "## Effet de la relecture sur le texte affiché", "",
                  "| Version | Réponses relues | Texte modifié | Faits attendus retirés |", "|---|---|---|---|"]
        lines += [f"| `{e.name}` | {x['reviewed']} | {x['changed']} | {x['lost_facts']} |"
                  for e, x in effects]
    lines += ["", "La constance exige cinq passages justes. Sans les formats invalides, elle porte sur les "
              "seules réponses exploitables, donc parfois sur moins de cinq passages : le critère est plus "
              "facile à remplir pour une version qui a eu plus de formats invalides.",
              "Les valeurs de p ne sont pas corrigées pour le nombre de comparaisons.", ""]
    return "\n".join(lines)
