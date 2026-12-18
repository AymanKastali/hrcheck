"""The answer the model must return: sentences, each citing one policy section by ID and quoting
it word for word.

The field descriptions go into the JSON schema the model is held to, so they are written for the
model. No length limits: a limit can make the model cut a quote mid-word, which then fails the
quote match anyway.
"""

from pydantic import BaseModel, Field


class DraftSentence(BaseModel):
    """One sentence of the answer and the policy words it relies on."""

    text: str = Field(description="One sentence of the answer, in plain language.")
    chunk_id: int = Field(description="The id of the one policy section this sentence relies on.")
    quote: str = Field(
        description="The exact words copied, word for word, from that section that support the "
        "sentence."
    )


class DraftAnswer(BaseModel):
    """The answer to the question. An empty list of sentences means the policy sections given
    do not answer the question."""

    sentences: list[DraftSentence] = Field(
        description="The sentences of the answer; empty if the sections do not answer the question."
    )
