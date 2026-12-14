"""Unit tests for the deterministic cleanup stages (pure functions) and the pipeline."""

from __future__ import annotations

import pytest

from dictate.core.config import CleanupConfig
from dictate.core.interfaces import AppContext
from dictate.core.session import SessionId
from dictate.pipeline.cleanup import CleanupPipeline
from dictate.pipeline.snippets import SnippetManager
from dictate.pipeline.stages import (
    apply_self_corrections,
    capitalize_and_punctuate,
    normalize_numbers,
    remove_fillers,
    spoken_punctuation,
)
from dictate.pipeline.validator import OutputValidator
from dictate.pipeline.vocabulary import VocabularyManager
from dictate.providers.fakes import FakeRewrite


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("hello new line world", "hello\nworld"),
        ("hello new paragraph world", "hello\n\nworld"),
        ("hello period world", "hello. world"),
        ("hello comma world", "hello, world"),
        ("hello question mark world", "hello? world"),
        ("hello exclamation mark world", "hello! world"),
        ("hello exclamation point", "hello!"),
        ("hello colon world semicolon done", "hello: world; done"),
        # The old test expected "( hello ) [ world ]", which no one wants to read.
        (
            "open parenthesis hello close parenthesis open bracket world close bracket",
            "(hello) [world]",
        ),
        ("quote hello end quote", '"hello"'),
        ("hello cap world", "hello World"),
        ("hello all caps world", "hello WORLD"),
        ("HELLO NEW LINE WORLD", "HELLO\nWORLD"),
        ("hello new line world period", "hello\nworld."),
        ("it apostrophe s fine", "it's fine"),
        ("hello ellipsis", "hello..."),
    ],
)
def test_spoken_punctuation(text: str, expected: str) -> None:
    assert spoken_punctuation(text) == expected


def test_punctuation_words_inside_other_words_are_untouched() -> None:
    assert spoken_punctuation("a periodic table and a commanding view") == (
        "a periodic table and a commanding view"
    )


def test_trailing_cap_is_left_alone() -> None:
    assert spoken_punctuation("put on your cap") == "put on your cap"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("um uh hello world", "hello world"),
        ("hello um world", "hello world"),
        ("hello world uh", "hello world"),
        ("hello, um, world", "hello, world"),
        ("hello like world", "hello world"),
        ("so, like, I was there", "so, I was there"),
        ("hello you know world", "hello world"),
        ("you know, it was late", "it was late"),
    ],
)
def test_fillers_removed(text: str, expected: str) -> None:
    assert remove_fillers(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "I like this",
        "it looks like rain",
        "I would like a coffee",
        "we like to ski",
        "do you like it",
        # "you know" at the start of a sentence is a real clause here, not a hedge.
        "you know what I mean",
        "as you know the answer",
        "like this one",
    ],
)
def test_real_words_are_never_removed(text: str) -> None:
    assert remove_fillers(text) == text


def test_filler_removal_keeps_newlines() -> None:
    assert remove_fillers("hello um\nworld uh") == "hello\nworld"


def test_filler_at_sentence_end_keeps_the_full_stop() -> None:
    assert remove_fillers("that is all uh.") == "that is all."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("hello world scratch that", ""),
        ("I want to go scratch that", ""),
        ("Send it. Then call me scratch that", "Send it."),
        ("I want to go scratch that I want to stay", "I want to stay"),
        ("Send it. scratch that. Next", "Next"),
        ("I want to go I mean I want to stay", "I want to stay"),
        # "I mean" alone is ordinary speech, so it is only a correction when the clause restarts.
        ("I mean it", "I mean it"),
        ("that was good I mean really good", "that was good I mean really good"),
        # The old test expected "red", which dropped the words "make it".
        ("make it blue actually make it red", "make it red"),
        ("meet at three actually make it four", "meet at four"),
    ],
)
def test_self_correction(text: str, expected: str) -> None:
    assert apply_self_corrections(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        # The old stage stripped a leading "no," / "wait," which changes the meaning of an answer.
        "no, that's wrong",
        "wait, what happened",
        "no way",
    ],
)
def test_leading_no_and_wait_are_not_treated_as_corrections(text: str) -> None:
    assert apply_self_corrections(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("four thirty", "4:30"),
        ("five o'clock", "5:00"),
        ("meet at twelve fifteen", "meet at 12:15"),
        ("one forty five", "1:45"),
        ("twenty dollars", "$20"),
        ("15 dollars", "$15"),
        ("one dollar", "$1"),
        ("twenty five dollars", "$25"),
        ("two hundred and fifty dollars", "$250"),
        ("one thousand five hundred dollars", "$1,500"),
        ("fifty percent", "50%"),
        ("7 percent", "7%"),
    ],
)
def test_inverse_text_normalization(text: str, expected: str) -> None:
    assert normalize_numbers(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "what percent is that",
        "four thirty-minute meetings",
        "I have two dollars and five cents".replace("two dollars", "some dollars"),
    ],
)
def test_normalization_leaves_non_numbers_alone(text: str) -> None:
    assert normalize_numbers(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("hello world", "Hello world."),
        ("hello world. how are you", "Hello world. How are you."),
        ("how are you? i am good", "How are you? I am good."),
        ("hello\nworld", "Hello\nWorld."),
        ("Hello world!", "Hello world!"),
        ("i think i'm done", "I think I'm done."),
        ("see i.e. this", "See i.e. this."),
        ("ask dr. smith", "Ask dr. smith."),
        ("", ""),
    ],
)
def test_capitalization_and_punctuation(text: str, expected: str) -> None:
    assert capitalize_and_punctuate(text) == expected


# --- dictionary: snippets and vocabulary --------------------------------------


def make_pipeline(**config: object) -> CleanupPipeline:
    return CleanupPipeline(
        CleanupConfig(**config),  # type: ignore[arg-type]
        VocabularyManager(),
        SnippetManager(),
        OutputValidator(),
    )


def test_snippets_expand_exactly_and_case_insensitively() -> None:
    snippets = SnippetManager({"addr": "123 Main St\\n(back)"})
    assert snippets.expand("my address is Addr") == "my address is 123 Main St\\n(back)"


def test_snippets_do_not_expand_inside_words() -> None:
    assert SnippetManager({"addr": "X"}).expand("an address") == "an address"


def test_replacements_are_single_pass() -> None:
    snippets = SnippetManager({"a": "b", "b": "c"})
    assert snippets.expand("a b") == "b c"


def test_vocabulary_longest_phrase_wins() -> None:
    vocab = VocabularyManager({"git hub": "GitHub", "git hub actions": "GitHub Actions"})
    assert vocab.correct("use git hub actions and git hub") == "use GitHub Actions and GitHub"


def test_vocabulary_replacement_with_backslash_is_literal() -> None:
    assert VocabularyManager({"path": r"C:\new"}).correct("the path") == r"the C:\new"


# --- pipeline ----------------------------------------------------------------


async def clean(pipeline: CleanupPipeline, text: str, context: AppContext) -> str:
    return (await pipeline.clean(SessionId.new(), text, context)).text


async def test_full_pipeline(context: AppContext) -> None:
    pipeline = make_pipeline()
    assert await clean(pipeline, "um hello new line world period", context) == "Hello\nWorld."


async def test_i_like_this_survives_the_whole_pipeline(context: AppContext) -> None:
    assert await clean(make_pipeline(), "I like this", context) == "I like this."


async def test_self_correction_through_pipeline(context: AppContext) -> None:
    assert await clean(make_pipeline(), "I want to go I mean I want to stay", context) == (
        "I want to stay."
    )


async def test_rules_only_output_is_not_rejected_by_the_llm_validator(context: AppContext) -> None:
    """Regression: the old pipeline ran the LLM validator on rules output and reverted to the
    raw text whenever rules shortened it (for example after removing fillers)."""
    result = await make_pipeline().clean(SessionId.new(), "um uh so I think uh it works", context)
    assert not result.fell_back_to_raw
    assert result.text == "So I think it works."


async def test_snippet_at_sentence_start_expands_despite_capitalization(
    context: AppContext,
) -> None:
    """Regression: capitalization ran first, so "Addr" never matched a case-sensitive trigger."""
    pipeline = make_pipeline()
    pipeline.snippets.add("addr", "123 Main St")
    assert (await clean(pipeline, "addr is where I live", context)).startswith("123 Main St")


async def test_stages_applied_tracking(context: AppContext) -> None:
    result = await make_pipeline().clean(SessionId.new(), "hello new line world", context)
    assert "punctuation" in result.stages_applied


async def test_empty_input(context: AppContext) -> None:
    result = await make_pipeline().clean(SessionId.new(), "  ", context)
    assert result.text == ""
    assert result.fell_back_to_raw


async def test_scratch_that_alone_yields_empty_text(context: AppContext) -> None:
    assert await clean(make_pipeline(), "hello world scratch that", context) == ""


# --- optional LLM path -------------------------------------------------------

LONG = "please send the quarterly report to the whole finance team before friday"


def llm_pipeline(rewrite: FakeRewrite, timeout: float = 0.5) -> CleanupPipeline:
    return CleanupPipeline(
        CleanupConfig(enable_llm=True),
        VocabularyManager(),
        SnippetManager(),
        OutputValidator(),
        rewrite=rewrite,
        rewrite_timeout_s=timeout,
    )


async def test_valid_llm_output_is_used(context: AppContext) -> None:
    class Polite(FakeRewrite):
        async def rewrite(self, session: SessionId, text: str, context: AppContext) -> str:
            return text.replace("the whole", "the entire")

    result = await llm_pipeline(Polite()).clean(SessionId.new(), LONG, context)
    assert result.used_llm
    assert "entire" in result.text


async def test_chatty_llm_output_is_rejected(context: AppContext) -> None:
    result = await llm_pipeline(FakeRewrite(prefix="Sure! Here is the text: ")).clean(
        SessionId.new(), LONG, context
    )
    assert not result.used_llm
    assert result.fell_back_to_raw
    assert (
        result.text == "Please send the quarterly report to the whole finance team before friday."
    )
    assert "llm_rejected" in result.stages_applied


async def test_llm_failure_falls_back_to_rules(context: AppContext) -> None:
    rewrite = FakeRewrite()
    rewrite.error = ConnectionError("ollama down")
    result = await llm_pipeline(rewrite).clean(SessionId.new(), LONG, context)
    assert result.fell_back_to_raw
    assert result.text.startswith("Please send")
    assert "llm_failed" in result.stages_applied


async def test_llm_timeout_falls_back_to_rules(context: AppContext) -> None:
    import asyncio

    class Slow(FakeRewrite):
        async def rewrite(self, session: SessionId, text: str, context: AppContext) -> str:
            await asyncio.sleep(1)
            return text

    result = await llm_pipeline(Slow(), timeout=0.05).clean(SessionId.new(), LONG, context)
    assert result.fell_back_to_raw
    assert "llm_timeout" in result.stages_applied


async def test_short_utterances_skip_the_llm(context: AppContext) -> None:
    result = await llm_pipeline(FakeRewrite(prefix="Sure! ")).clean(
        SessionId.new(), "send it now", context
    )
    assert not result.used_llm
    assert not result.fell_back_to_raw
    assert result.text == "Send it now."


async def test_llm_disabled_by_default(context: AppContext) -> None:
    pipeline = CleanupPipeline(
        CleanupConfig(),
        VocabularyManager(),
        SnippetManager(),
        OutputValidator(),
        rewrite=FakeRewrite("X "),
    )
    result = await pipeline.clean(SessionId.new(), LONG, context)
    assert not result.used_llm
