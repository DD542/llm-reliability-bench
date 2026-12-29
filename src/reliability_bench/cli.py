import argparse
import json
import shutil
import sys
from pathlib import Path

import anthropic

from . import assistant as assistant_module
from . import compare, data, grading, metrics, offline, runner
from .llm import MissingCredentials, QuotaExhausted, make_client
from .retriever import BM25Retriever


def cmd_validate(config: data.Config, args) -> int:
    corpus, questions = data.load_corpus(config.corpus), data.load_questions(config.questions)
    problems = data.validate(corpus, questions)
    print(f"{len(corpus)} passages, {len(questions)} questions")
    for t, label in metrics.LABELS.items():
        print(f"  {label} : {sum(q.type == t for q in questions)}")
    recall = metrics.retrieval_recall(questions, BM25Retriever(list(corpus.values())), config.top_k)
    if recall["recall"] is not None:
        print(f"Recherche : preuves retrouvées pour {100 * recall['recall']:.0f} % des "
              f"{recall['questions']} questions (top {config.top_k})")
    if recall["missed"]:
        print(f"  Preuves incomplètes : {', '.join(recall['missed'])}")
    for problem in problems:
        print(f"PROBLÈME  {problem}")
    return 1 if problems else 0


def cmd_run(config: data.Config, args) -> int:
    corpus, questions = data.load_corpus(config.corpus), data.load_questions(config.questions)
    if problems := data.validate(corpus, questions):
        print("\n".join(problems), file=sys.stderr)
        return 1
    if args.limit:
        questions = data.sample_by_type(questions, args.limit)
    if args.variant in ("oracle", "null"):
        assistant = offline.OfflineAssistant(args.variant, questions, corpus)
        judge = offline.OfflineJudge()
    else:
        judge = make_client(config.judge.provider)
        assistant = assistant_module.VARIANTS[args.variant](
            config, corpus, make_client(config.assistant.provider)
        )

    out = args.results / (args.name or args.variant)
    runner.check_manifest(out, manifest(config, args.variant, questions))
    runner.run(config, questions, assistant, grading.Grader(config, corpus, judge), out)
    return write_report(config, questions, out)


def manifest(config: data.Config, variant: str, questions: list) -> dict:
    return {
        "variant": variant,
        "question_ids": [q.id for q in questions],
        "corpus_sha256": data.file_hash(config.corpus),
        "questions_sha256": data.file_hash(config.questions),
        "code_sha256": {
            name: data.file_hash(Path(__file__).with_name(name))
            for name in ("assistant.py", "retriever.py", "grading.py", "data.py", "llm.py")
        },
        "config": config.model_dump(mode="json", exclude={"corpus", "questions", "workers", "prices"}),
    }


def cmd_regrade(config: data.Config, args) -> int:
    source, out = args.results / args.name, args.results / args.to
    original = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    for name, path in (("corpus_sha256", config.corpus), ("questions_sha256", config.questions)):
        if original[name] != data.file_hash(path):
            raise ValueError("le corpus ou les questions ont changé depuis cette évaluation.")
    by_id = {q.id: q for q in data.load_questions(config.questions)}
    questions = [by_id[i] for i in original["question_ids"]]
    config.runs_per_question = original["config"]["runs_per_question"]
    if len(data.read_jsonl(source / "answers.jsonl")) < len(questions) * config.runs_per_question:
        raise ValueError("évaluation incomplète : terminez-la avant de la renoter.")

    corpus = data.load_corpus(config.corpus)
    grader = grading.Grader(config, corpus, make_client(config.judge.provider))
    runner.check_manifest(out, {
        **manifest(config, original["variant"], questions), "answers_from": original,
    })
    shutil.copyfile(source / "answers.jsonl", out / "answers.jsonl")
    runner.run(config, questions, None, grader, out)
    return write_report(config, questions, out)


def cmd_report(config: data.Config, args) -> int:
    out = args.results / args.name
    ids = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["question_ids"]
    questions = [q for q in data.load_questions(config.questions) if q.id in ids]
    return write_report(config, questions, out)


def cmd_compare(config: data.Config, args) -> int:
    evaluations = [compare.Evaluation(args.results / name) for name in args.names]
    compare.check_comparable(evaluations)
    text = compare.render(config, data.load_questions(config.questions), evaluations)
    (args.results / "comparison.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


def write_report(config: data.Config, questions: list, out: Path) -> int:
    summary = metrics.summarize(
        config, questions,
        *(data.read_jsonl(out / f"{f}.jsonl") for f in ("answers", "grades", "errors")),
    )
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = metrics.render(out.name, summary)
    (out / "report.md").write_text(report, encoding="utf-8")
    print(report)
    if summary["failed_runs"]:
        print("Certains passages ont échoué : relancez la même commande pour les compléter.")
        return 2
    return 0


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("doit être au moins 1")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="reliability-bench", description="Banc d'essai de fiabilité pour assistants documentaires."
    )
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--results", type=Path, default=Path("results"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate", help="contrôle le corpus et les questions, sans appel à une IA")
    p = sub.add_parser("run", help="lance l'évaluation (payant, sauf oracle et null)")
    p.add_argument("--variant", choices=[*assistant_module.VARIANTS, "oracle", "null"], default="baseline")
    p.add_argument("--name", help="nom du dossier de résultats (par défaut, celui de la variante)")
    p.add_argument("--limit", type=positive_int,
                   help="nombre de questions pour un essai, réparties entre les types")
    p = sub.add_parser("regrade", help="renote des réponses déjà obtenues (appels au juge seulement)")
    p.add_argument("--name", required=True, help="évaluation dont les réponses sont reprises")
    p.add_argument("--to", required=True, help="nom du nouveau dossier de résultats")
    p = sub.add_parser("report", help="recalcule le rapport à partir des lignes brutes")
    p.add_argument("--name", required=True)
    p = sub.add_parser("compare", help="compare des évaluations question par question")
    p.add_argument("names", nargs="+", help="dossiers de résultats, le premier sert de référence")
    args = parser.parse_args()
    commands = {"validate": cmd_validate, "run": cmd_run, "regrade": cmd_regrade,
                "report": cmd_report, "compare": cmd_compare}
    try:
        return commands[args.command](data.load_config(args.config), args)
    except (ValueError, FileNotFoundError, MissingCredentials, anthropic.AuthenticationError,
            anthropic.CredentialsError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    except QuotaExhausted as e:
        print(f"Pause : {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
