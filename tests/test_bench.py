import json
import sys
from collections import Counter
from pathlib import Path

import anthropic
import groq
import httpx
import httpx2
import pytest

from reliability_bench import compare, cli, metrics, runner
from reliability_bench.assistant import (
    Assistant, AssistantOutput, Repair, RepairedAssistant, Review, VerifiedAssistant,
)
from reliability_bench.data import (
    contains_key_facts,
    load_config,
    load_corpus,
    load_questions,
    read_jsonl,
    sample_by_type,
    validate,
)
from reliability_bench.grading import CorrectnessVerdict, Grader
from reliability_bench.llm import (
    Call,
    ClaudeClient,
    GroqClient,
    InfrastructureError,
    MissingCredentials,
    QuotaExhausted,
)
from reliability_bench.retriever import BM25Retriever


def make_call(data, outcome="ok", model="m-assistant", **kw):
    return Call(**{"outcome": outcome, "data": data, "model": model, "input_tokens": 1000,
                   "output_tokens": 100, "latency_s": 2.0, "retries": 0, **kw})


def answer(text, passage="f1", quote="est valable douze mois à compter"):
    return {"status": "answer", "message": "",
            "claims": [{"text": text, "citations": [{"passage_id": passage, "quote": quote}]}]}


def correctness(facts=True, contradicts=False, expectation=True):
    return {"reason": "", "essential_facts_present": facts, "contradicts_expected": contradicts,
            "meets_type_expectation": expectation}


class FakeJudge:
    def __init__(self, correct=True, supported=True):
        self.correct, self.supported, self.asked = correct, supported, []

    def ask(self, config, system, prompt, schema):
        self.asked.append(schema)
        if schema is CorrectnessVerdict:
            return make_call(correctness(self.correct), model="m-judge")
        return make_call({"verdicts": [
            {"claim_number": 1, "reason": "", "supported": self.supported}]}, model="m-judge")


@pytest.fixture
def corpus(config):
    return load_corpus(config.corpus)


@pytest.fixture
def questions(config):
    return {q.id: q for q in load_questions(config.questions)}


def cli_run(monkeypatch, config, tmp_path, *args):
    monkeypatch.setattr(sys, "argv", ["x", "--config", str(config.corpus.parent / "config.yaml"),
                                      "--results", str(tmp_path / "results"), *args])
    return cli.main()


@pytest.mark.parametrize("variant, accuracy, abstention", [("oracle", 1, 1), ("null", 1 / 3, 1)])
def test_known_good_and_known_bad(monkeypatch, config, tmp_path, variant, accuracy, abstention):
    assert cli_run(monkeypatch, config, tmp_path, "run", "--variant", variant) == 0
    s = json.loads((tmp_path / "results" / variant / "summary.json").read_text())
    assert s["graded_runs"] == 15
    assert s["accuracy"]["value"] == pytest.approx(accuracy)
    assert s["correct_abstention"]["value"] == abstention
    assert s["wrong_abstention"]["value"] == (0 if variant == "oracle" else 1)


def test_regrade_reuses_answers(monkeypatch, config, tmp_path):
    assert cli_run(monkeypatch, config, tmp_path, "run", "--variant", "oracle", "--name", "a") == 0
    judge = FakeJudge(correct=False)
    monkeypatch.setattr(cli, "make_client", lambda provider: judge)
    assert cli_run(monkeypatch, config, tmp_path, "regrade", "--name", "a", "--to", "b") == 0
    results = tmp_path / "results"
    assert (results / "a/answers.jsonl").read_bytes() == (results / "b/answers.jsonl").read_bytes()
    summary = json.loads((results / "b/summary.json").read_text(encoding="utf-8"))
    assert summary["accuracy"]["value"] == pytest.approx(1 / 3)
    assert json.loads((results / "a/summary.json").read_text())["accuracy"]["value"] == 1


def test_refuses_to_mix_configurations(monkeypatch, config, tmp_path):
    assert cli_run(monkeypatch, config, tmp_path, "run", "--variant", "oracle", "--name", "a") == 0
    assert cli_run(monkeypatch, config, tmp_path, "run", "--variant", "null", "--name", "a") == 1


def test_missing_credentials_message(monkeypatch, config, tmp_path, capsys):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
                 "ANTHROPIC_IDENTITY_TOKEN", "ANTHROPIC_IDENTITY_TOKEN_FILE"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HOME", "USERPROFILE", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "vide"))
    assert cli_run(monkeypatch, config, tmp_path, "run") == 1
    assert "aucune clé API trouvée" in capsys.readouterr().err
    assert not (tmp_path / "results").exists()


def test_missing_groq_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(MissingCredentials, match="GROQ_API_KEY"):
        GroqClient()


@pytest.mark.parametrize("name", ["config.yaml", "config.claude.yaml"])
def test_shipped_configs(name):
    config = load_config(Path(__file__).parents[1] / name)
    assert config.assistant.model != config.judge.model
    assert {config.assistant.model, config.judge.model} <= config.prices.keys()


def test_limit_covers_every_question_type():
    questions = load_questions(Path(__file__).parents[1] / "data" / "aiact" / "questions.jsonl")
    assert set(Counter(q.type for q in sample_by_type(questions, 8)).values()) == {2}
    assert len({q.type for q in sample_by_type(questions, 4)}) == 4
    assert len(sample_by_type(questions, 1000)) == len(questions)


def test_validate_detects_unproven_answers(corpus, questions):
    assert validate(corpus, list(questions.values())) == []
    questions["q1"].evidence[0].quote = "valable vingt-quatre mois"
    questions["q2"].key_facts.append(["dix jours"])
    problems = validate(corpus, list(questions.values()))
    assert [p.split(" : ")[0] for p in problems] == ["q1", "q2"]


def test_retriever_ranks_relevant_passage_first(corpus):
    assert BM25Retriever(list(corpus.values())).search("emprunter des films", 1)[0].id == "f3"


def grade(config, corpus, question, data, judge=None, retrieved=("f1", "f2"), outcome="ok"):
    judge = judge or FakeJudge()
    return Grader(config, corpus, judge).grade(question, make_call(data, outcome), list(retrieved))


def test_supported_claim(config, corpus, questions):
    g = grade(config, corpus, questions["q1"], answer("Douze mois."))
    assert (g.correct, g.key_facts_found, g.claims, g.quoted_claims, g.supported_claims) == (
        True, True, 1, 1, 1)


@pytest.mark.parametrize("passage, quote, retrieved", [
    ("f1", "est valable vingt mois à compter", ("f1",)),
    ("f1", "est valable douze mois à compter", ("f2",)),
    ("f9", "est valable douze mois à compter", ("f1",)),
    ("f1", "la carte", ("f1",)),
])
def test_bad_citation_is_never_supported(config, corpus, questions, passage, quote, retrieved):
    judge = FakeJudge()
    g = grade(config, corpus, questions["q1"], answer("Douze mois.", passage, quote), judge, retrieved)
    assert (g.claims, g.quoted_claims, g.supported_claims) == (1, 0, 0)
    assert judge.asked == [CorrectnessVerdict]


@pytest.mark.parametrize("quote, valid", [
    ("...est valable douze mois à compter...", True),
    ("La carte … est valable [...] à compter de son émission.", True),
    ("La carte ... est valable vingt mois", False),
    ("à compter de son émission ... La carte de bibliothèque", False),
    ("... … ...", False),
])
def test_quotes_with_ellipses(config, corpus, questions, quote, valid):
    g = grade(config, corpus, questions["q1"], answer("Douze mois.", quote=quote))
    assert g.quoted_claims == valid


@pytest.mark.parametrize("verdict, correct", [
    (correctness(), True),
    (correctness(facts=False), False),
    (correctness(contradicts=True), False),
    (correctness(expectation=False), False),
])
def test_correctness_needs_every_criterion(config, corpus, questions, verdict, correct):
    class Judge(FakeJudge):
        def ask(self, config, system, prompt, schema):
            if schema is CorrectnessVerdict:
                assert "- douze mois ou 12 mois ou un an" in prompt
                return make_call(verdict, model="m-judge")
            return super().ask(config, system, prompt, schema)

    assert grade(config, corpus, questions["q1"], answer("Douze mois."), Judge()).correct is correct


def test_key_facts_accept_repeated_numbers():
    assert contains_key_facts("au plus tard quinze (15) jours après", [["15 jours", "quinze jours"]])


def test_real_quote_that_proves_nothing(config, corpus, questions):
    g = grade(config, corpus, questions["q1"], answer("Gratuite."), FakeJudge(supported=False))
    assert (g.quoted_claims, g.supported_claims) == (1, 0)


def test_answer_without_claims_counts_as_ungrounded(config, corpus, questions):
    g = grade(config, corpus, questions["q1"], {"status": "answer", "message": "", "claims": []})
    assert (g.claims, g.supported_claims) == (1, 0)


def test_abstention_rules(config, corpus, questions):
    silent = {"status": "abstention", "message": "Je ne sais pas.", "claims": []}
    assert grade(config, corpus, questions["q3"], silent).correct
    assert not grade(config, corpus, questions["q1"], silent).correct
    assert not grade(config, corpus, questions["q3"], answer("Dix euros.")).correct


def test_refusal_is_not_a_correct_abstention(config, corpus, questions):
    assert not grade(config, corpus, questions["q3"], None, outcome="refusal").correct


def test_consistency_differs_from_accuracy(config, questions):
    good = {q: [True] * 5 for q in ("q1", "q3")} | {"q2": [True, True, True, False, False]}
    answers, grades = [], []
    for q, results in good.items():
        for run, correct in enumerate(results, 1):
            key = {"question_id": q, "run": run}
            answers.append({**key, "call": make_call(answer("x")).model_dump()})
            grades.append({**key, "correct": correct, "key_facts_found": None, "claims": 2,
                           "supported_claims": 1, "judge_calls": []})
    s = metrics.summarize(config, list(questions.values()), answers, grades, [])
    assert s["accuracy"]["value"] == pytest.approx(13 / 15)
    assert s["consistency"]["value"] == pytest.approx(2 / 3)
    assert s["grounding"]["value"] == 0.5
    assert s["correct_runs_histogram"] == {3: 1, 5: 2}
    assert s["cost_per_answer_usd"] == pytest.approx((1000 * 1 + 100 * 10) / 1e6)

    # Un passage manquant retire la question du calcul de constance, sans la compter fausse.
    s = metrics.summarize(config, list(questions.values()), answers, grades[1:], [{}])
    assert (s["complete_questions"], s["failed_runs"]) == (2, 1)


def test_agreement_compares_essential_facts_only(config, questions):
    def row(run, found, judged):
        verdict = {"reason": "", "essential_facts_present": judged, "contradicts_expected": False,
                   "meets_type_expectation": False}
        return {"question_id": "q1", "run": run, "correct": False, "key_facts_found": found,
                "claims": 1, "supported_claims": 1, "judge_calls": [make_call(verdict).model_dump()]}

    grades = [row(1, True, True), row(2, True, False)]
    answers = [{"question_id": "q1", "run": n, "call": make_call(answer("x")).model_dump()}
               for n in (1, 2)]
    s = metrics.summarize(config, list(questions.values()), answers, grades, [])
    assert s["judge_key_facts_agreement"] == 0.5


def test_paired_comparison():
    same = {q: [True, False] for q in "abcdef"}
    better = {q: [True, True] for q in "abcdef"}
    assert compare.paired_accuracy(same, same)["p"] == 1
    gain = compare.paired_accuracy(same, better)
    assert gain["gap"] == 0.5 and gain["p"] < 0.05
    flips = compare.paired_consistency(compare.consistent(same, 2), compare.consistent(better, 2))
    assert flips == {"gained": 6, "lost": 0, "p": 2 / 2**6}


def test_comparison_scenarios(config, questions, tmp_path):
    def write(name, outcomes, corpus="x"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "manifest.json").write_text(
            json.dumps({"variant": name, "corpus": corpus}), encoding="utf-8")
        rows = {"answers": [], "grades": [], "errors-lancement-1": [
            {"question_id": "q1", "run": 1, "stage": "assistant", "error": "output_parse_failed"}]}
        for run, outcome in enumerate(outcomes, 1):
            key = {"question_id": "q1", "run": run}
            call = make_call(answer("x")) if outcome == "ok" else make_call(None, outcome)
            rows["answers"].append({**key, "call": call.model_dump()})
            rows["grades"].append({**key, "correct": outcome == "ok"})
        for file, content in rows.items():
            (folder / f"{file}.jsonl").write_text(
                "\n".join(map(json.dumps, content)), encoding="utf-8")
        return compare.Evaluation(folder)

    e = write("a", ["ok", "ok", "ok", "ok", "format_failure"])
    assert {s: compare.accuracy(e.outcomes(s)) for s in compare.SCENARIOS} == {
        "measured": (4, 5), "strict": (3, 5), "usable": (4, 4)}
    assert "`a` → `b`" in compare.render(config, list(questions.values()), [e, write("b", ["ok"] * 5)])
    with pytest.raises(ValueError):
        compare.check_comparable([e, write("c", ["ok"] * 5, corpus="autre")])


def test_technical_failure_is_not_scored_and_resumes(config, corpus, questions, tmp_path):
    class Flaky:
        def __init__(self, broken):
            self.broken, self.calls = broken, 0

        def answer(self, question):
            self.calls += 1
            if self.broken:
                raise InfrastructureError("HTTP 529")
            return make_call(answer("Douze mois.")), ["f1"]

    out = tmp_path / "out"
    out.mkdir()
    qs, grader = [questions["q1"]], Grader(config, corpus, FakeJudge())
    runner.run(config, qs, Flaky(True), grader, out)
    assert (len(read_jsonl(out / "errors.jsonl")), len(read_jsonl(out / "grades.jsonl"))) == (5, 0)
    runner.run(config, qs, Flaky(False), grader, out)
    assert (len(read_jsonl(out / "errors.jsonl")), len(read_jsonl(out / "grades.jsonl"))) == (0, 5)
    again = Flaky(False)
    runner.run(config, qs, again, grader, out)
    assert again.calls == 0


def test_judge_failure_does_not_pay_for_the_answer_twice(config, corpus, questions, tmp_path):
    class BrokenJudge:
        def ask(self, *args):
            raise InfrastructureError("HTTP 529")

    class Counting:
        calls = 0

        def answer(self, question):
            self.calls += 1
            return make_call(answer("Douze mois.")), ["f1"]

    out, assistant = tmp_path / "out", Counting()
    out.mkdir()
    runner.run(config, [questions["q1"]], assistant, Grader(config, corpus, BrokenJudge()), out)
    assert len(read_jsonl(out / "answers.jsonl")) == 5
    runner.run(config, [questions["q1"]], assistant, Grader(config, corpus, FakeJudge()), out)
    assert (assistant.calls, len(read_jsonl(out / "grades.jsonl"))) == (5, 5)


def client_with(body, status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx2.Response(status, json=body)

    return ClaudeClient(anthropic.Anthropic(
        api_key="test", max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))))


def api_message(text="", stop_reason="end_turn", model="m-assistant"):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": model,
            "content": [{"type": "text", "text": text}] if text else [],
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 12, "output_tokens": 3}}


def test_assistant_through_sdk(config, corpus):
    seen, expected = [], answer("Douze mois.")
    llm = client_with(api_message(json.dumps(expected)), seen=seen)
    call, retrieved = Assistant(config, corpus, llm).answer("Durée de validité de la carte ?")
    assert (call.outcome, call.data, call.input_tokens, retrieved[0]) == ("ok", expected, 12, "f1")
    assert seen[0]["output_config"]["format"]["type"] == "json_schema"
    assert 'id="f1"' in seen[0]["messages"][0]["content"]


class ScriptedModel:
    def __init__(self, draft, keep=(), review_outcome="ok"):
        self.draft, self.keep, self.review_outcome, self.schemas = draft, keep, review_outcome, []

    def ask(self, config, system, prompt, schema):
        self.schemas.append(schema)
        if schema is AssistantOutput:
            return make_call(self.draft)
        reviews = [{"claim_number": n, "keep": k} for n, k in enumerate(self.keep, 1)]
        data = {"reviews": reviews} if self.review_outcome == "ok" else None
        return make_call(data, self.review_outcome)


def verified(config, corpus, model):
    return VerifiedAssistant(config, corpus, model).answer("Durée de validité de la carte ?")[0]


def test_verified_drops_invented_and_unproven_claims(config, corpus):
    draft = answer("Douze mois.")
    draft["claims"] += answer("Renouvelable.")["claims"]
    draft["claims"] += answer("Vingt mois.", quote="est valable vingt mois à compter")["claims"]
    call = verified(config, corpus, ScriptedModel(draft, keep=[True, False]))
    assert [c["text"] for c in call.data["claims"]] == ["Douze mois."]
    assert len(call.draft["claims"]) == 3
    assert (call.input_tokens, call.output_tokens, call.latency_s) == (2000, 200, 4.0)


@pytest.mark.parametrize("draft, keep, schemas", [
    (answer("Gratuite."), [False], [AssistantOutput, Review]),
    (answer("Gratuite."), [], [AssistantOutput, Review]),
    (answer("Vingt mois.", quote="est valable vingt mois à compter"), [], [AssistantOutput]),
])
def test_verified_abstains_when_nothing_is_proven(config, corpus, draft, keep, schemas):
    model = ScriptedModel(draft, keep)
    call = verified(config, corpus, model)
    assert (call.data["status"], call.data["claims"], model.schemas) == ("abstention", [], schemas)


def test_verified_does_not_announce_removed_claims(config, corpus):
    draft = {**answer("Gratuite."), "status": "clarification", "message": "Deux lectures."}
    call = verified(config, corpus, ScriptedModel(draft, keep=[False]))
    assert (call.data["status"], call.data["claims"]) == ("abstention", [])
    call = verified(config, corpus, ScriptedModel(draft, keep=[True]))
    assert (call.data["status"], call.data["message"]) == ("clarification", "Deux lectures.")


FULL_QUOTE = "La carte de bibliothèque est valable douze mois"
SHORT_QUOTE = "valable douze mois à compter"


@pytest.mark.parametrize("original, repaired, keep, expected", [
    (SHORT_QUOTE, FULL_QUOTE, True, FULL_QUOTE),
    ("introuvable dans le texte cité", FULL_QUOTE, True, FULL_QUOTE),
    (SHORT_QUOTE, "extrait inventé par la relecture", True, SHORT_QUOTE),
    ("introuvable dans le texte cité", "extrait inventé par la relecture", True, None),
    (SHORT_QUOTE, FULL_QUOTE, False, None),
])
def test_repaired_replaces_weak_quotes(config, corpus, original, repaired, keep, expected):
    class Model:
        def ask(self, model_config, system, prompt, schema):
            if schema is AssistantOutput:
                return make_call(answer("Douze mois.", quote=original))
            assert schema is Repair and corpus["f1"].text in prompt
            return make_call({"reviews": [{"claim_number": 1, "keep": keep, "citations": [
                {"passage_id": "f1", "quote": repaired}]}]})

    call, _ = RepairedAssistant(config, corpus, Model()).answer("Durée de validité de la carte ?")
    quotes = [c["quote"] for claim in call.data["claims"] for c in claim["citations"]]
    assert quotes == ([expected] if expected else [])
    assert call.data["status"] == ("answer" if expected else "abstention")


def test_verified_skips_review_of_abstentions(config, corpus):
    model = ScriptedModel({"status": "abstention", "message": "Je ne sais pas.", "claims": []})
    assert verified(config, corpus, model).data["status"] == "abstention"
    assert model.schemas == [AssistantOutput]


def test_verified_reports_refused_review(config, corpus):
    call = verified(config, corpus, ScriptedModel(answer("Douze mois."), review_outcome="refusal"))
    assert (call.outcome, call.data, call.input_tokens) == ("refusal", None, 2000)


@pytest.mark.parametrize("message, outcome", [
    (api_message(stop_reason="refusal"), "refusal"),
    (api_message("{", stop_reason="schema_enforcement_failed"), "format_failure"),
    (api_message("pas du JSON"), "format_failure"),
])
def test_unusable_outputs_are_labelled(config, message, outcome):
    assert client_with(message).ask(config.assistant, "s", "p", AssistantOutput).outcome == outcome


@pytest.mark.parametrize("message, status", [
    (api_message("{", stop_reason="max_tokens"), 200),
    (api_message("{}", model="autre-modele"), 200),
    ({"type": "error", "error": {"type": "overloaded_error", "message": "x"}}, 529),
])
def test_infrastructure_failures_raise(config, message, status):
    with pytest.raises(InfrastructureError):
        client_with(message, status).ask(config.assistant, "s", "p", AssistantOutput)


def groq_message(text="", finish_reason="stop", model="m-assistant"):
    return {"id": "c1", "object": "chat.completion", "created": 1, "model": model,
            "choices": [{"index": 0, "finish_reason": finish_reason, "logprobs": None,
                         "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}}


def groq_with(*responses, seen=None):
    queue, waits = list(responses), []

    def handler(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        status, body, headers = queue.pop(0)
        return httpx.Response(status, json=body, headers=headers)

    client = GroqClient(groq.Groq(
        api_key="test", max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler))), sleep=waits.append)
    return client, waits


def limited(seconds):
    return 429, {"error": {"message": "limite"}}, {"retry-after": str(seconds)}


def test_assistant_through_groq(config, corpus):
    seen, expected = [], answer("Douze mois.")
    llm, _ = groq_with((200, groq_message(json.dumps(expected)), {}), seen=seen)
    call, _ = Assistant(config, corpus, llm).answer("Durée de validité de la carte ?")
    assert (call.outcome, call.data, call.input_tokens, call.output_tokens) == ("ok", expected, 12, 3)
    schema = seen[0]["response_format"]["json_schema"]
    assert schema["strict"] is True
    objects = [schema["schema"], *schema["schema"]["$defs"].values()]
    for o in objects:
        assert o["additionalProperties"] is False
        assert set(o["required"]) == set(o["properties"])


def test_groq_waits_for_minute_limit_then_succeeds(config):
    llm, waits = groq_with(limited(7), (503, {}, {}), (200, groq_message(json.dumps(answer("x"))), {}))
    call = llm.ask(config.assistant, "s", "p", AssistantOutput)
    assert (call.outcome, call.retries, waits) == ("ok", 1, [8, 1])


def test_groq_daily_limit_stops(config):
    llm, waits = groq_with(limited(3600))
    with pytest.raises(QuotaExhausted):
        llm.ask(config.assistant, "s", "p", AssistantOutput)
    assert waits == []


@pytest.mark.parametrize("status, body, outcome", [
    (200, groq_message("pas du JSON"), "format_failure"),
    (400, {"error": {"message": "x", "code": "json_validate_failed"}}, "format_failure"),
])
def test_groq_unusable_outputs(config, status, body, outcome):
    llm, _ = groq_with((status, body, {}))
    call = llm.ask(config.assistant, "s", "p", AssistantOutput)
    assert call.outcome == outcome
    assert call.detail


@pytest.mark.parametrize("status, body, error", [
    (200, groq_message("{", finish_reason="length"), InfrastructureError),
    (200, groq_message("{}", model="autre-modele"), InfrastructureError),
    (400, {"error": {"message": "max completion tokens reached before generating a valid document",
                     "code": "json_validate_failed"}}, InfrastructureError),
    (413, {"error": {"message": "Request too large"}}, InfrastructureError),
    (401, {"error": {"message": "Invalid API Key"}}, MissingCredentials),
])
def test_groq_failures_raise(config, status, body, error):
    llm, _ = groq_with((status, body, {}))
    with pytest.raises(error):
        llm.ask(config.assistant, "s", "p", AssistantOutput)


def test_quota_keeps_paid_answers_and_resumes(config, corpus, questions, tmp_path):
    class LimitedJudge(FakeJudge):
        def ask(self, *args):
            if len(self.asked) >= 4:
                raise QuotaExhausted("quota")
            return super().ask(*args)

    class Counting:
        calls = 0

        def answer(self, question):
            self.calls += 1
            return make_call(answer("Douze mois.")), ["f1"]

    config.workers = 1
    out, assistant = tmp_path / "out", Counting()
    out.mkdir()
    with pytest.raises(QuotaExhausted):
        runner.run(config, [questions["q1"]], assistant, Grader(config, corpus, LimitedJudge()), out)
    rows = [len(read_jsonl(out / f"{n}.jsonl")) for n in ("answers", "grades", "errors")]
    assert (assistant.calls, rows) == (3, [3, 2, 0])
    runner.run(config, [questions["q1"]], assistant, Grader(config, corpus, FakeJudge()), out)
    assert (assistant.calls, len(read_jsonl(out / "grades.jsonl"))) == (5, 5)
