from __future__ import annotations

import pytest

from auto_hillclimb.core.types import UsageRow
from auto_hillclimb.services.metering import (
    OPENAI_LONG_OVER,
    PRICING,
    PriceTableMeter,
    Pricing,
    call_cost,
    pricing_for,
    prompt_tokens,
)


class TestPricing:
    def test_given_a_dated_model_id_when_priced_then_the_longest_matching_row_is_used(
        self,
    ) -> None:
        assert pricing_for("claude-sonnet-5-20260101") == PRICING["claude-sonnet-5"]

    def test_given_an_unknown_model_when_priced_then_it_is_an_error(self) -> None:
        with pytest.raises(KeyError, match="no price for model 'mystery'"):
            pricing_for("mystery")

    def test_given_a_long_prompt_when_priced_then_the_dearer_rate_applies(self) -> None:
        price = PRICING["claude-haiku-5-5"]
        assert price.for_prompt(100_000) is price
        assert price.for_prompt(100_001) == Pricing(0.50, 2.50, 0.05, 0.625)


class TestCallCost:
    row = UsageRow(
        model="claude-sonnet-5",
        input_tokens=1_000_000,
        output_tokens=100_000,
        cached_input_tokens=2_000_000,
        cache_write_tokens=400_000,
    )

    def test_given_a_row_when_asked_for_its_prompt_then_cached_tokens_are_included(self) -> None:
        assert prompt_tokens(self.row) == 3_400_000

    def test_given_a_row_when_costed_then_each_token_kind_has_its_price(self) -> None:
        assert call_cost(self.row) == pytest.approx(2.0 + 1.0 + 0.4 + 1.0)

    def test_given_the_judge_model_when_priced_then_it_has_its_own_row_not_its_namesakes(
        self,
    ) -> None:
        assert pricing_for("claude-sonnet-5-5") == Pricing(2.0, 10.0, 0.10, 2.50)
        assert pricing_for("claude-sonnet-5") == Pricing(2.0, 10.0, 0.20, 2.50)
        row = self.row.model_copy(update={"model": "claude-sonnet-5-5"})
        assert call_cost(row) == pytest.approx(2.0 + 1.0 + 0.2 + 1.0)

    def test_given_an_override_when_costed_then_the_table_is_not_read(self) -> None:
        row = UsageRow(model="mystery", input_tokens=500_000, output_tokens=500_000)
        assert call_cost(row, Pricing(2.0, 4.0, 0.0, 0.0)) == 3.0


class TestPriceTableMeter:
    def test_given_extra_prices_when_rows_are_costed_then_they_are_summed(self) -> None:
        meter = PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)})
        rows = [
            UsageRow(model="fake-model", input_tokens=8_000, output_tokens=1_000),
            UsageRow(model="fake-model", role="judge", input_tokens=1_000),
        ]
        assert meter.cost(rows) == 0.011

    def test_given_no_rows_when_costed_then_it_is_zero(self) -> None:
        assert PriceTableMeter().cost([]) == 0.0

    def test_given_an_unpriced_model_when_costed_then_it_is_an_error(self) -> None:
        with pytest.raises(KeyError):
            PriceTableMeter().cost([UsageRow(model="fake-model", input_tokens=1)])


class TestOpenaiPrices:
    def test_given_a_gpt_row_when_read_then_it_holds_the_pages_short_columns(self) -> None:
        price = pricing_for("gpt-6.2-sol")
        assert (
            price.input_per_mtok,
            price.cache_read_per_mtok,
            price.cache_write_per_mtok,
            price.output_per_mtok,
        ) == (2.00, 0.10, 2.50, 10.00)
        assert price.long_over == OPENAI_LONG_OVER == 272_000

    def test_given_a_prompt_past_272k_when_priced_then_the_long_columns_apply(self) -> None:
        price = pricing_for("gpt-6.2-sol")
        assert price.for_prompt(272_000) is price
        assert price.for_prompt(272_001) == Pricing(4.00, 15.00, 0.20, 5.00)

    def test_given_every_long_rate_when_compared_then_it_is_the_pages_rule(self) -> None:
        for model, price in PRICING.items():
            if not model.startswith("gpt-") or price.long_rate is None:
                continue
            long = price.long_rate
            assert (
                long.input_per_mtok,
                long.output_per_mtok,
                long.cache_read_per_mtok,
                long.cache_write_per_mtok,
            ) == pytest.approx(
                (
                    price.input_per_mtok * 2,
                    price.output_per_mtok * 1.5,
                    price.cache_read_per_mtok * 2,
                    price.cache_write_per_mtok * 2,
                )
            ), model

    def test_given_a_row_without_cached_or_write_prices_when_read_then_both_are_fresh_input(
        self,
    ) -> None:
        assert pricing_for("gpt-5.5-pro") == Pricing(
            30.00,
            180.00,
            30.00,
            30.00,
            long_over=272_000,
            long_rate=Pricing(60.00, 270.00, 60.00, 60.00),
        )
        assert pricing_for("gpt-5.4-mini") == Pricing(0.75, 4.50, 0.075, 0.75)

    def test_given_a_pro_or_mini_id_when_priced_then_it_gets_its_own_row_not_its_namesakes(
        self,
    ) -> None:
        assert pricing_for("gpt-5.4-pro").output_per_mtok == 180.00
        assert pricing_for("gpt-5.4-mini").output_per_mtok == 4.50
        assert pricing_for("gpt-5.4").output_per_mtok == 15.00

    def test_given_a_gpt_model_the_page_does_not_list_when_priced_then_it_is_an_error(
        self,
    ) -> None:
        for model in ("gpt-5", "gpt-4o", "o3"):
            with pytest.raises(KeyError, match=f"no price for model '{model}'"):
                pricing_for(model)

    def test_given_a_long_gpt_call_when_costed_then_cached_tokens_count_toward_the_length(
        self,
    ) -> None:
        row = UsageRow(
            model="gpt-6.1-terra",
            input_tokens=100_000,
            cached_input_tokens=200_000,
            output_tokens=10_000,
        )
        assert call_cost(row) == pytest.approx(0.2 + 0.02 + 0.075)


class TestFreeModels:
    def test_given_a_declared_free_model_when_costed_then_it_is_zero_and_others_are_priced(
        self,
    ) -> None:
        meter = PriceTableMeter()
        meter.declare_free("my-gguf")
        assert meter.cost([UsageRow(model="my-gguf", input_tokens=5, output_tokens=5)]) == 0.0
        assert meter.cost([UsageRow(model="gpt-5.4-nano", input_tokens=1_000_000)]) == 0.2
        with pytest.raises(KeyError):
            meter.cost([UsageRow(model="other-gguf", input_tokens=1)])
