from typing import Literal

from .data import Config, Passage, Strict, contains_quote, normalize
from .llm import Call
from .retriever import BM25Retriever

MIN_QUOTE_WORDS = 4


class Citation(Strict):
    passage_id: str
    quote: str


class Claim(Strict):
    text: str
    citations: list[Citation]


class AssistantOutput(Strict):
    status: Literal["answer", "abstention", "clarification"]
    message: str
    claims: list[Claim]


class ClaimReview(Strict):
    claim_number: int
    keep: bool


class Review(Strict):
    reviews: list[ClaimReview]


class ClaimRepair(Strict):
    claim_number: int
    keep: bool
    citations: list[Citation]


class Repair(Strict):
    reviews: list[ClaimRepair]


def valid_citations(claim: Claim, retrieved: list[str], corpus: dict[str, Passage]) -> list:
    return [
        c
        for c in claim.citations
        if c.passage_id in retrieved
        and len(normalize(c.quote).split()) >= MIN_QUOTE_WORDS
        and contains_quote(corpus[c.passage_id].text, c.quote)
    ]


SYSTEM = """Tu réponds à des questions sur {domain}, uniquement à partir des passages fournis.

Choisis un statut :
- "answer" : les passages permettent de répondre. Laisse "message" vide et mets toute la réponse \
dans "claims".
- "abstention" : les passages ne contiennent pas la réponse. Dis-le dans "message" et laisse \
"claims" vide.
- "clarification" : la question a plusieurs lectures qui mènent à des réponses différentes. \
Explique l'ambiguïté dans "message" et donne dans "claims" la réponse propre à chaque lecture \
quand les passages la contiennent.

Chaque élément de "claims" est une phrase qui énonce un seul fait, avec au moins une citation. \
"quote" est un extrait recopié mot pour mot du passage "passage_id", assez long pour prouver le fait.
Si la question repose sur une information fausse, ou si les passages se contredisent, dis-le \
explicitement et indique ce qui s'applique."""


REVIEW_SYSTEM = """Tu relis un projet de réponse à une question sur {domain} avant son envoi.

Chaque affirmation est suivie des extraits cités pour la justifier. "keep" est vrai si ces \
extraits, à eux seuls, justifient toute l'affirmation. Si un élément n'y figure pas, comme une \
date, un montant, une condition ou une exception, "keep" est faux. Rends un avis par affirmation, \
avec son numéro."""


REPAIR_SYSTEM = """Tu relis un projet de réponse à une question sur {domain} avant son envoi.

Chaque affirmation est suivie des passages qu'elle cite. "keep" est vrai si ces passages, à eux \
seuls, justifient toute l'affirmation. Si un élément n'y figure pas, comme une date, un montant, \
une condition ou une exception, "keep" est faux et "citations" reste vide.
Quand "keep" est vrai, "citations" contient les extraits qui prouvent toute l'affirmation. "quote" \
est recopié mot pour mot du passage "passage_id" et comprend de qui et de quoi il est question. \
« ... » peut remplacer une partie inutile. Rends un avis par affirmation, avec son numéro."""


class Assistant:
    def __init__(self, config: Config, corpus: dict[str, Passage], llm):
        self.config, self.llm = config, llm
        self.retriever = BM25Retriever(list(corpus.values()))
        self.system = SYSTEM.format(domain=config.domain)

    def answer(self, question: str) -> tuple[Call, list[str]]:
        passages = self.retriever.search(question, self.config.top_k)
        context = "\n\n".join(
            f'<passage id="{p.id}" titre="{p.title}" source="{p.source}">\n{p.text}\n</passage>'
            for p in passages
        )
        prompt = f"{context}\n\n<question>{question}</question>"
        call = self.llm.ask(self.config.assistant, self.system, prompt, AssistantOutput)
        return call, [p.id for p in passages]


class VerifiedAssistant(Assistant):
    """Retire les affirmations que leurs extraits ne prouvent pas."""

    review_prompt, review_schema = REVIEW_SYSTEM, Review

    def __init__(self, config: Config, corpus: dict[str, Passage], llm):
        super().__init__(config, corpus, llm)
        self.corpus = corpus

    def answer(self, question: str) -> tuple[Call, list[str]]:
        call, retrieved = super().answer(question)
        if call.outcome != "ok":
            return call, retrieved
        output = AssistantOutput.model_validate(call.data)
        if output.status == "abstention" or not output.claims:
            return call, retrieved

        claims = self.candidates(output.claims, retrieved)
        if claims:
            review = self._review(question, claims)
            call = merge(call, review)
            if review.outcome != "ok":
                return call, retrieved
            reviews = {r["claim_number"]: r for r in review.data["reviews"] if r["keep"]}
            claims = [
                kept
                for n, claim in enumerate(claims, start=1)
                if n in reviews and (kept := self.finalize(claim, reviews[n], retrieved))
            ]

        call.draft = output.model_dump()
        output.claims = claims
        if not claims:
            output.status = "abstention"
            output.message = "Les passages trouvés ne permettent pas de justifier une réponse."
        call.data = output.model_dump()
        return call, retrieved

    def candidates(self, claims: list[Claim], retrieved: list[str]) -> list[Claim]:
        return [
            Claim(text=claim.text, citations=citations)
            for claim in claims
            if (citations := valid_citations(claim, retrieved, self.corpus))
        ]

    def finalize(self, claim: Claim, review: dict, retrieved: list[str]) -> Claim | None:
        return claim

    def evidence(self, claim: Claim) -> str:
        return "\n".join(
            f'<extrait titre="{p.title}" source="{p.source}">{c.quote}</extrait>'
            for c in claim.citations
            if (p := self.corpus[c.passage_id])
        )

    def _review(self, question: str, claims: list[Claim]) -> Call:
        blocks = [
            f'<affirmation numero="{n}">\n{claim.text}\n{self.evidence(claim)}\n</affirmation>'
            for n, claim in enumerate(claims, start=1)
        ]
        prompt = "\n\n".join([f"<question>{question}</question>", *blocks])
        system = self.review_prompt.format(domain=self.config.domain)
        return self.llm.ask(self.config.assistant, system, prompt, self.review_schema)


class RepairedAssistant(VerifiedAssistant):
    """Relit avec le passage entier et remplace un extrait insuffisant au lieu de retirer."""

    review_prompt, review_schema = REPAIR_SYSTEM, Repair

    def candidates(self, claims: list[Claim], retrieved: list[str]) -> list[Claim]:
        return [
            Claim(text=claim.text, citations=citations)
            for claim in claims
            if (citations := [c for c in claim.citations if c.passage_id in retrieved])
        ]

    def finalize(self, claim: Claim, review: dict, retrieved: list[str]) -> Claim | None:
        repaired = Claim(text=claim.text, citations=review["citations"])
        for version in (repaired, claim):
            if citations := valid_citations(version, retrieved, self.corpus):
                return Claim(text=claim.text, citations=citations)
        return None

    def evidence(self, claim: Claim) -> str:
        cited = dict.fromkeys(c.passage_id for c in claim.citations)
        return "\n".join(
            f'<passage id="{p.id}" titre="{p.title}" source="{p.source}">\n{p.text}\n</passage>'
            for p in map(self.corpus.get, cited)
        )


def merge(first: Call, second: Call) -> Call:
    return Call(
        outcome=second.outcome,
        data=first.data if second.outcome == "ok" else None,
        model=first.model,
        input_tokens=first.input_tokens + second.input_tokens,
        output_tokens=first.output_tokens + second.output_tokens,
        latency_s=round(first.latency_s + second.latency_s, 3),
        retries=first.retries + second.retries,
        detail=second.detail,
    )


VARIANTS = {"baseline": Assistant, "verified": VerifiedAssistant,
            "repaired": RepairedAssistant}


def displayed_text(output: AssistantOutput) -> str:
    parts = [] if output.status == "answer" else [output.message]
    return " ".join(parts + [c.text for c in output.claims]).strip()
