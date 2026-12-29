import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from itertools import zip_longest
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

QuestionType = Literal["answerable", "absent", "ambiguous", "contradictory"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Passage(Strict):
    id: str
    title: str
    text: str
    source: str


class Evidence(Strict):
    passage: str
    quote: str


class Question(Strict):
    id: str
    type: QuestionType
    question: str
    gold: str
    key_facts: list[list[str]] = []
    evidence: list[Evidence] = []


class ModelConfig(Strict):
    provider: Literal["groq", "anthropic"] = "anthropic"
    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_tokens: int

    @model_validator(mode="after")
    def check_effort(self):
        if self.provider == "groq" and self.effort in ("xhigh", "max"):
            raise ValueError("Groq accepte seulement les efforts low, medium et high")
        return self


class Price(Strict):
    input: float
    output: float


class Config(Strict):
    domain: str
    corpus: Path
    questions: Path
    runs_per_question: int
    workers: int
    top_k: int
    assistant: ModelConfig
    judge: ModelConfig
    prices: dict[str, Price]


def load_config(path: Path) -> Config:
    config = Config.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    config.corpus = path.parent / config.corpus
    config.questions = path.parent / config.questions
    return config


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").split("\n")
    return [json.loads(line) for line in lines if line.strip()]


def load_corpus(path: Path) -> dict[str, Passage]:
    passages = [Passage.model_validate(row) for row in read_jsonl(path)]
    if not passages:
        raise ValueError(f"Corpus vide ou introuvable : {path}")
    corpus = {p.id: p for p in passages}
    if len(corpus) != len(passages):
        raise ValueError("Identifiants de passages en double dans le corpus")
    return corpus


def load_questions(path: Path) -> list[Question]:
    questions = [Question.model_validate(row) for row in read_jsonl(path)]
    if not questions:
        raise ValueError(f"Aucune question trouvée : {path}")
    return questions


def sample_by_type(questions: list[Question], limit: int) -> list[Question]:
    by_type = defaultdict(list)
    for q in questions:
        by_type[q.type].append(q)
    rounds = zip_longest(*by_type.values())
    return [q for group in rounds for q in group if q is not None][:limit]


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("’", "'").replace("‘", "'")
    text = re.sub(r"[«»“”\"]", " ", text)
    text = re.sub(r"[‐‑–—]", "-", text)
    return re.sub(r"\s+", " ", text).strip()


def contains_quote(text: str, quote: str) -> bool:
    haystack, position = normalize(text), 0
    for fragment in re.split(r"\[?(?:\.{3}|…)\]?", quote):
        fragment = normalize(fragment)
        found = haystack.find(fragment, position)
        if found < 0:
            return False
        position = found + len(fragment)
    return True


def contains_key_facts(text: str, key_facts: list[list[str]]) -> bool:
    haystack = re.sub(r" \(\d+\)", "", normalize(text))
    return all(
        any(re.search(rf"(?<!\w){re.escape(normalize(form))}(?!\w)", haystack) for form in forms)
        for forms in key_facts
    )


def validate(corpus: dict[str, Passage], questions: list[Question]) -> list[str]:
    problems = []
    seen_ids, seen_texts = set(), set()
    for q in questions:
        if q.id in seen_ids:
            problems.append(f"{q.id} : identifiant en double")
        if normalize(q.question) in seen_texts:
            problems.append(f"{q.id} : question en double")
        seen_ids.add(q.id)
        seen_texts.add(normalize(q.question))

        if q.type == "absent":
            if q.evidence or q.key_facts:
                problems.append(f"{q.id} : une question sans réponse ne peut avoir ni preuve ni repère")
            continue
        if not q.evidence:
            problems.append(f"{q.id} : aucune preuve")
        for e in q.evidence:
            if e.passage not in corpus:
                problems.append(f"{q.id} : passage inconnu {e.passage}")
            elif normalize(e.quote) not in normalize(corpus[e.passage].text):
                problems.append(f"{q.id} : extrait introuvable dans {e.passage}")
        if not q.key_facts:
            problems.append(f"{q.id} : aucun repère")
        elif not contains_key_facts(q.gold, q.key_facts):
            problems.append(f"{q.id} : la réponse attendue ne contient pas ses propres repères")
    return problems
