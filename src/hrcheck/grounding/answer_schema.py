"""The answer the model must return: whether the policy sections answer the question, then
sentences, each citing one policy section by ID and quoting it word for word.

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
    """The answer to the question: first whether the policy sections given answer it, then the
    sentences, which are empty when they do not."""

    # First field: the model generates fields in schema order, so it decides on coverage before
    # it writes any sentence.
    sections_answer_question: bool = Field(
        description="true only if the policy sections state the answer to the question; false if "
        "they do not, including when they only touch the topic or say nothing about it."
    )
    sentences: list[DraftSentence] = Field(
        description="The sentences of the answer; empty when sections_answer_question is false."
    )
