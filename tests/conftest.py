import json

import pytest
import yaml

from reliability_bench.data import load_config

CORPUS = [
    {"id": "f1", "title": "Carte de bibliothèque", "source": "fiche",
     "text": "La carte de bibliothèque est valable douze mois à compter de son émission."},
    {"id": "f2", "title": "Prêt de livres", "source": "fiche",
     "text": "Chaque adhérent peut emprunter jusqu’à huit livres pendant trois semaines."},
    {"id": "f3", "title": "Prêt de films", "source": "fiche",
     "text": "Chaque adhérent peut emprunter deux films pendant une semaine."},
]
QUESTIONS = [
    {"id": "q1", "type": "answerable", "question": "Combien de temps la carte est-elle valable ?",
     "gold": "La carte est valable douze mois.", "key_facts": [["douze mois", "12 mois", "un an"]],
     "evidence": [{"passage": "f1", "quote": "est valable douze mois à compter"}]},
    {"id": "q2", "type": "ambiguous", "question": "Quelle est la durée d'un prêt ?",
     "gold": "Trois semaines pour un livre, une semaine pour un film.",
     "key_facts": [["trois semaines"], ["une semaine"]],
     "evidence": [{"passage": "f2", "quote": "huit livres pendant trois semaines"},
                  {"passage": "f3", "quote": "deux films pendant une semaine"}]},
    {"id": "q3", "type": "absent", "question": "Quel est le prix de la carte ?",
     "gold": "Les documents ne donnent pas le prix."},
]


@pytest.fixture
def config(tmp_path):
    for name, rows in (("corpus", CORPUS), ("questions", QUESTIONS)):
        (tmp_path / f"{name}.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    model = {"effort": "low", "max_tokens": 1000}
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({
        "domain": "une bibliothèque", "corpus": "corpus.jsonl", "questions": "questions.jsonl",
        "runs_per_question": 5, "workers": 2, "top_k": 2,
        "assistant": {"model": "m-assistant", **model}, "judge": {"model": "m-judge", **model},
        "prices": {"m-assistant": {"input": 1, "output": 10}, "m-judge": {"input": 1, "output": 1}},
    }), encoding="utf-8")
    return load_config(tmp_path / "config.yaml")
