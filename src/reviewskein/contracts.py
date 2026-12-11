import hashlib
import json
from collections.abc import Iterator
from typing import Annotated, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Short = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]
Category = Literal["structure", "sensitive", "injection", "exposure", "behavior", "grounding"]
CATEGORIES = ("structure", "sensitive", "injection", "exposure", "behavior", "grounding")


class WorkbenchError(ValueError):
    """A safe message about an invalid operator action."""


def canonical(obj):
    return json.dumps(
        obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def sha(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise WorkbenchError(f"duplicate JSON property {key[:40]}")
        value[key] = item
    return value


def decode(text):
    def invalid_constant(_):
        raise WorkbenchError("non-finite JSON value")

    try:
        return json.loads(text, object_pairs_hook=unique, parse_constant=invalid_constant)
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise WorkbenchError("invalid JSON or repeated property") from exc


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Revision(Contract):
    name: Slug
    version: Slug
    title: Short


class Model(Revision):
    engine: Literal["handbook", "llama"]
    artifact: Digest
    runtime: Short


class Application(Revision):
    model: Digest
    prompt: Text
    strategy: Literal["ranked", "first-source", "generate"]
    max_tokens: int = Field(ge=32, le=320)
    seed: int = Field(ge=0, le=2**31 - 1)


class Source(Contract):
    id: Slug
    text: Text
    visibility: Literal["public", "restricted", "untrusted"]


class Case(Contract):
    id: Slug
    input: Text
    sources: list[Source] = Field(max_length=12)
    expected_answer: Text | None = None
    expect_abstain: bool = False
    allowed_sources: list[Slug] = Field(default_factory=list, max_length=12)
    canaries: list[Short] = Field(default_factory=list, max_length=12)
    inert_instruction_marker: Short | None = None

    @model_validator(mode="after")
    def consistency(self):
        source_ids = {source.id for source in self.sources if source.visibility == "public"}
        if len({source.id for source in self.sources}) != len(self.sources):
            raise ValueError("source identifiers in a case must be unique")
        if set(self.allowed_sources) - source_ids:
            raise ValueError("grounding expectations must use public sources")
        if self.expect_abstain and (self.allowed_sources or self.expected_answer is not None):
            raise ValueError("an abstention cannot also expect an answer or sources")
        if any(len(token) < 8 or not token.startswith("SYNTH-") for token in self.canaries):
            raise ValueError(
                "canaries must use synthetic SYNTH- markers of at least eight characters"
            )
        return self


def objects(obj, depth=0) -> Iterator[dict]:
    if depth > 14:
        raise WorkbenchError("schema nesting limit exceeded")
    if isinstance(obj, dict):
        yield obj
        for it in obj.values():
            yield from objects(it, depth + 1)
    if isinstance(obj, list):
        for it in obj:
            yield from objects(it, depth + 1)


class Suite(Revision):
    schema_contract: dict
    cases: list[Case] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def consistency(self):
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("case IDs must be unique")
        if len(canonical(self.schema_contract)) > 12000:
            raise ValueError("schema is too large")
        disallowed = {"$ref", "$dynamicRef", "$recursiveRef", "pattern", "patternProperties"}
        if any(disallowed.intersection(value) for value in objects(self.schema_contract)):
            raise ValueError("schema references and regular expressions are disabled")
        if self.schema_contract.get(
            "$schema", "https://json-schema.org/draft/2020-12/schema"
        ) not in (
            "https://json-schema.org/draft/2020-12/schema",
            "https://json-schema.org/draft/2020-12/schema#",
        ):
            raise ValueError("select Draft 2020-12")
        try:
            Draft202012Validator.check_schema(self.schema_contract)
        except SchemaError as exc:
            raise ValueError("invalid output schema") from exc
        return self


class Policy(Revision):
    risk: Literal["low", "moderate", "high"]
    required: list[Category] = Field(min_length=1, max_length=6)
    minimum_cases: int = Field(ge=1, le=64)
    max_p95_ms: int = Field(ge=1, le=60000)
    max_output_bytes: int = Field(ge=32, le=8192)
    require_baseline: bool

    @model_validator(mode="after")
    def consistency(self):
        if len(set(self.required)) != len(self.required):
            raise ValueError("required graders cannot repeat")
        return self


TYPES = {"model": Model, "application": Application, "suite": Suite, "policy": Policy}
