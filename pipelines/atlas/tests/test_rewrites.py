"""Tests for pure helpers in atlas.assets.llm.rewrites."""

from datetime import UTC, datetime
from types import SimpleNamespace

import polars as pl

from atlas.assets.llm.rewrites import (
    MODEL_ID,
    REWRITE_TOOL_NAME,
    SYSTEM_PROMPT,
    build_prompt,
    build_rewrite_df,
    parse_tool_rewrite,
)


class TestPromptAndModelConfig:
    def test_uses_claude_haiku_5_5_and_no_em_dash_rule(self) -> None:
        assert MODEL_ID == "claude-haiku-5-5"
        assert "—" not in SYSTEM_PROMPT.replace("the character '—'", "")
        assert "Never use em dashes" in SYSTEM_PROMPT


class TestBuildPrompt:
    def test_includes_all_fields(self) -> None:
        prompt = build_prompt("EGFR", "Epidermal growth factor receptor", "Mediates growth.")
        assert "EGFR" in prompt
        assert "Epidermal growth factor receptor" in prompt
        assert "Mediates growth." in prompt

    def test_none_function_raw_yields_placeholder(self) -> None:
        prompt = build_prompt("EGFR", "Epidermal growth factor receptor", None)
        assert "none available" in prompt.lower()

    def test_none_gene_symbol_omits_gene_line(self) -> None:
        prompt = build_prompt(None, "Some protein", "Does X.")
        assert "Gene:" not in prompt
        assert "Some protein" in prompt

    def test_all_none_returns_string(self) -> None:
        prompt = build_prompt(None, None, None)
        assert isinstance(prompt, str)
        assert len(prompt) > 0


class TestParseToolRewrite:
    def test_valid_dict_tool_block(self) -> None:
        blocks = [
            {
                "type": "tool_use",
                "name": REWRITE_TOOL_NAME,
                "input": {
                    "function_friendly": "It phosphorylates substrates.",
                    "tagline": "Receptor kinase driving proliferation.",
                },
            }
        ]
        ff, tl = parse_tool_rewrite(blocks)
        assert ff == "It phosphorylates substrates."
        assert tl == "Receptor kinase driving proliferation."

    def test_valid_sdk_object_tool_block(self) -> None:
        blocks = [
            SimpleNamespace(type="text", text="ignored"),
            SimpleNamespace(
                type="tool_use",
                name=REWRITE_TOOL_NAME,
                input={"function_friendly": "Mechanistic summary.", "tagline": "Short tagline."},
            ),
        ]
        ff, tl = parse_tool_rewrite(blocks)
        assert ff == "Mechanistic summary."
        assert tl == "Short tagline."

    def test_null_or_blank_fields_return_nones(self) -> None:
        blocks = [
            {
                "type": "tool_use",
                "name": REWRITE_TOOL_NAME,
                "input": {"function_friendly": None, "tagline": "   "},
            }
        ]
        ff, tl = parse_tool_rewrite(blocks)
        assert ff is None
        assert tl is None

    def test_wrong_tool_or_empty_blocks_return_nones(self) -> None:
        assert parse_tool_rewrite([]) == (None, None)
        assert parse_tool_rewrite(
            [{"type": "tool_use", "name": "other_tool", "input": {"function_friendly": "x"}}]
        ) == (None, None)

    def test_non_string_field_values_are_rejected(self) -> None:
        blocks = [
            {
                "type": "tool_use",
                "name": REWRITE_TOOL_NAME,
                "input": {"function_friendly": 42, "tagline": True},
            }
        ]
        ff, tl = parse_tool_rewrite(blocks)
        assert ff is None
        assert tl is None


class TestBuildRewriteDf:
    def test_correct_columns(self) -> None:
        now = datetime.now(UTC)
        df = build_rewrite_df(
            accessions=["P00001", "P00002"],
            function_friendlies=["Does A.", None],
            taglines=["Tag A.", "Tag B."],
            generated_at=now,
        )
        assert set(df.columns) == {
            "uniprot_accession",
            "function_friendly",
            "tagline",
            "model_id",
            "generated_at",
        }
        assert df["model_id"][0] == MODEL_ID

    def test_row_count_matches_input(self) -> None:
        now = datetime.now(UTC)
        df = build_rewrite_df(
            accessions=["P00001", "P00002", "P00003"],
            function_friendlies=["A.", "B.", None],
            taglines=["T1.", "T2.", "T3."],
            generated_at=now,
        )
        assert df.height == 3

    def test_null_function_friendly_preserved(self) -> None:
        now = datetime.now(UTC)
        df = build_rewrite_df(
            accessions=["P00001"],
            function_friendlies=[None],
            taglines=["Tag."],
            generated_at=now,
        )
        assert df["function_friendly"].dtype == pl.String
        assert df["function_friendly"][0] is None
