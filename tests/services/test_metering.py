from __future__ import annotations

import pytest

from auto_hillclimb.core.types import UsageRow
from auto_hillclimb.services.metering import (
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
