import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .data import Config, Question, read_jsonl
from .llm import Call, InfrastructureError, QuotaExhausted


def check_manifest(out: Path, manifest: dict) -> None:
    path = out / "manifest.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise ValueError(
                f"{out} contient des résultats d'une autre configuration. Choisissez un autre --name."
            )
        return
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(config: Config, questions: list[Question], assistant, grader, out: Path) -> None:
    answers_path, grades_path = out / "answers.jsonl", out / "grades.jsonl"
    answers = {(r["question_id"], r["run"]): r for r in read_jsonl(answers_path)}
    graded = {(r["question_id"], r["run"]) for r in read_jsonl(grades_path)}
    todo = [
        (q, n)
        for n in range(1, config.runs_per_question + 1)
        for q in questions
        if (q.id, n) not in graded
    ]
    if not todo:
        return

    quota: list[QuotaExhausted] = []

    def work(q: Question, n: int) -> tuple[dict | None, dict | None, dict | None]:
        if quota:
            return None, None, None
        key = {"question_id": q.id, "run": n}
        row, is_new = answers.get((q.id, n)), False
        if row is None:
            try:
                call, retrieved = assistant.answer(q.question)
            except InfrastructureError as e:
                return None, None, {**key, "stage": "assistant", "error": str(e)}
            except QuotaExhausted as e:
                quota.append(e)
                return None, None, None
            row, is_new = {**key, "retrieved": retrieved, "call": call.model_dump()}, True
        try:
            grade = grader.grade(q, Call.model_validate(row["call"]), row["retrieved"])
        except InfrastructureError as e:
            return (row if is_new else None), None, {**key, "stage": "judge", "error": str(e)}
        except QuotaExhausted as e:
            quota.append(e)
            return (row if is_new else None), None, None
        return (row if is_new else None), {**key, **grade.model_dump()}, None

    with (
        answers_path.open("a", encoding="utf-8") as fa,
        grades_path.open("a", encoding="utf-8") as fg,
        (out / "errors.jsonl").open("w", encoding="utf-8") as fe,
        ThreadPoolExecutor(config.workers) as pool,
    ):
        futures = [pool.submit(work, q, n) for q, n in todo]
        done = 0
        try:
            for future in as_completed(futures):
                for handle, row in zip((fa, fg, fe), future.result()):
                    if row is not None:
                        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                        handle.flush()
                done += future.result()[1] is not None
                print(f"\r{done}/{len(todo)}", end="", flush=True)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    print()
    if quota:
        raise quota[0]
