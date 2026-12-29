import math
import re
import unicodedata
from collections import Counter

from .data import Passage

STOPWORDS = set(
    "a au aux avec ce ces cet cette d dans de des du elle en est et il ils je l la le les leur "
    "leurs lors mais ne nous on ou par pas plus pour qu quand que quel quelle quelles quels qui "
    "s sa se ses si son sont sur un une vous y c n t doit doivent peut etre ont".split()
)


def tokenize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("œ", "oe")
    return [t[:6] for t in re.findall(r"[a-z0-9]+", text) if t not in STOPWORDS]


class BM25Retriever:
    def __init__(self, passages: list[Passage], k1: float = 1.5, b: float = 0.75):
        self.passages, self.k1, self.b = passages, k1, b
        self.counts = [Counter(tokenize(f"{p.title} {p.text}")) for p in passages]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.mean_length = sum(self.lengths) / len(self.lengths)
        df = Counter(term for c in self.counts for term in c)
        n = len(passages)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, top_k: int) -> list[Passage]:
        terms = set(tokenize(query))
        scored = []
        for i, counts in enumerate(self.counts):
            norm = self.k1 * (1 - self.b + self.b * self.lengths[i] / self.mean_length)
            score = sum(
                self.idf[t] * counts[t] * (self.k1 + 1) / (counts[t] + norm)
                for t in terms
                if t in counts
            )
            if score > 0:
                scored.append((-score, i))
        return [self.passages[i] for _, i in sorted(scored)[:top_k]]
