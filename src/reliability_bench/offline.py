import re

from .assistant import AssistantOutput
from .data import Passage, Question
from .llm import Call


def _call(data: dict) -> Call:
    return Call(outcome="ok", data=data, model="offline", input_tokens=0, output_tokens=0,
                latency_s=0.0, retries=0)


class OfflineAssistant:
    def __init__(self, mode: str, questions: list[Question], corpus: dict[str, Passage]):
        self.mode, self.corpus = mode, corpus
        self.by_text = {q.question: q for q in questions}

    def answer(self, question: str) -> tuple[Call, list[str]]:
        q = self.by_text[question]
        if self.mode == "null" or q.type == "absent":
            output = AssistantOutput(status="abstention", message="Je ne sais pas.", claims=[])
            return _call(output.model_dump()), []
        citations = [{"passage_id": e.passage, "quote": e.quote} for e in q.evidence]
        output = AssistantOutput(
            status="clarification" if q.type == "ambiguous" else "answer",
            message="",
            claims=[{"text": q.gold, "citations": citations}],
        )
        return _call(output.model_dump()), [e.passage for e in q.evidence]


class OfflineJudge:
    def ask(self, config, system, prompt, schema) -> Call:
        if schema.__name__ == "CorrectnessVerdict":
            gold = re.search(r"<reponse_attendue>(.*?)</reponse_attendue>", prompt, re.S)[1]
            answer = re.search(r"<reponse_a_noter>(.*?)</reponse_a_noter>", prompt, re.S)[1]
            same = gold == answer
            return _call({"reason": "comparaison littérale", "essential_facts_present": same,
                          "contradicts_expected": not same, "meets_type_expectation": same})
        numbers = re.findall(r'<affirmation numero="(\d+)">', prompt)
        return _call({"verdicts": [
            {"claim_number": int(n), "reason": "extrait présent", "supported": True} for n in numbers
        ]})
