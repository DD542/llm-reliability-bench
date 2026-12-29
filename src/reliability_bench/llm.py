import time
from typing import Literal

import anthropic
import groq
from pydantic import BaseModel, ValidationError

from .data import ModelConfig


class InfrastructureError(Exception):
    """Aucune réponse exploitable, pour une raison étrangère à la qualité du modèle."""


class QuotaExhausted(Exception):
    """Quota journalier atteint : il faut reprendre plus tard."""


class Call(BaseModel):
    outcome: Literal["ok", "refusal", "format_failure"]
    data: dict | None = None
    model: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    retries: int
    draft: dict | None = None
    detail: str | None = None


class MissingCredentials(Exception):
    """Aucun identifiant disponible pour appeler l'API."""


class ClaudeClient:
    def __init__(self, client: anthropic.Anthropic | None = None):
        self.client = client or anthropic.Anthropic(max_retries=4)
        if not (self.client.api_key or self.client.auth_token or self.client.custom_auth):
            raise MissingCredentials(
                "aucune clé API trouvée. Définissez ANTHROPIC_API_KEY ou lancez `ant auth login`."
            )

    def ask(self, config: ModelConfig, system: str, prompt: str, schema: type[BaseModel]) -> Call:
        # Pas de modèle de secours : on veut noter le modèle demandé, pas un remplaçant.
        # Un refus est donc enregistré comme tel.
        start = time.perf_counter()
        try:
            raw = self.client.messages.with_raw_response.create(
                model=config.model,
                max_tokens=config.max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={
                    "effort": config.effort,
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(schema),
                    },
                },
            )
            message = raw.parse()
        except anthropic.AuthenticationError:
            raise
        except anthropic.APIStatusError as e:
            raise InfrastructureError(f"HTTP {e.status_code} : {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise InfrastructureError(f"connexion : {e}") from e
        latency = time.perf_counter() - start

        if message.model != config.model:
            raise InfrastructureError(f"modèle servi inattendu : {message.model}")

        def result(outcome: str, data: dict | None = None) -> Call:
            return Call(
                outcome=outcome,
                data=data,
                model=message.model,
                input_tokens=message.usage.input_tokens,
                output_tokens=message.usage.output_tokens,
                latency_s=round(latency, 3),
                retries=raw.retries_taken,
            )

        if message.stop_reason == "refusal":
            return result("refusal")
        if message.stop_reason == "schema_enforcement_failed":
            return result("format_failure")
        if message.stop_reason != "end_turn":
            raise InfrastructureError(f"réponse interrompue : {message.stop_reason}")
        text = "".join(block.text for block in message.content if block.type == "text")
        try:
            return result("ok", schema.model_validate_json(text).model_dump())
        except ValidationError:
            return result("format_failure")


class GroqClient:
    MAX_WAIT_S = 120
    MAX_RETRIES = 4

    def __init__(self, client: groq.Groq | None = None, sleep=time.sleep):
        try:
            self.client = client or groq.Groq(max_retries=0)
        except groq.GroqError as e:
            raise MissingCredentials("aucune clé API trouvée. Définissez GROQ_API_KEY.") from e
        self.sleep = sleep

    def ask(self, config: ModelConfig, system: str, prompt: str, schema: type[BaseModel]) -> Call:
        reasoning = (
            {"include_reasoning": False}
            if config.model.startswith("openai/gpt-oss")
            else {"reasoning_format": "hidden"}
        )
        request = {
            "model": config.model,
            "max_completion_tokens": config.max_tokens,
            "reasoning_effort": config.effort,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": schema.model_json_schema(),
                },
            },
            **reasoning,
        }
        completion, latency, retries, failure = self._send(request)

        def result(outcome: str, data: dict | None = None, detail: str | None = None) -> Call:
            usage = completion.usage if completion else None
            return Call(
                outcome=outcome,
                data=data,
                model=config.model,
                input_tokens=usage.prompt_tokens if usage else 0,
                output_tokens=usage.completion_tokens if usage else 0,
                latency_s=round(latency, 3),
                retries=retries,
                detail=detail,
            )

        if completion is None:
            return result("format_failure", detail=failure)
        if completion.model != config.model:
            raise InfrastructureError(f"modèle servi inattendu : {completion.model}")
        choice = completion.choices[0]
        if choice.finish_reason != "stop":
            raise InfrastructureError(f"réponse interrompue : {choice.finish_reason}")
        try:
            return result("ok", schema.model_validate_json(choice.message.content or "").model_dump())
        except ValidationError:
            return result("format_failure", detail=choice.message.content)

    def _send(self, request: dict):
        retries = waits = 0
        while True:
            start = time.perf_counter()
            try:
                completion = self.client.chat.completions.create(**request)
                return completion, time.perf_counter() - start, retries, None
            except groq.AuthenticationError as e:
                raise MissingCredentials("la clé GROQ_API_KEY est refusée par Groq.") from e
            except groq.RateLimitError as e:
                delay = retry_after(e)
                waits += 1
                if delay > self.MAX_WAIT_S or waits > 20:
                    raise QuotaExhausted(
                        f"quota Groq atteint pour {request['model']}. Relancez la même commande "
                        f"plus tard, elle reprendra ici. Réponse de Groq : {e.message}"
                    ) from e
                self.sleep(delay)
            except groq.APIStatusError as e:
                if "max completion tokens reached" in e.response.text:
                    raise InfrastructureError("réponse interrompue : max_tokens atteint") from e
                if "json_validate_failed" in e.response.text:
                    return None, time.perf_counter() - start, retries, e.response.text
                if e.status_code < 500 or retries == self.MAX_RETRIES:
                    raise InfrastructureError(f"HTTP {e.status_code} : {e.message}") from e
                self.sleep(2**retries)
                retries += 1
            except groq.APIConnectionError as e:
                if retries == self.MAX_RETRIES:
                    raise InfrastructureError(f"connexion : {e}") from e
                self.sleep(2**retries)
                retries += 1


def retry_after(error: groq.RateLimitError) -> float:
    try:
        return float(error.response.headers["retry-after"]) + 1
    except (KeyError, ValueError):
        return 20


def make_client(provider: str):
    return GroqClient() if provider == "groq" else ClaudeClient()
