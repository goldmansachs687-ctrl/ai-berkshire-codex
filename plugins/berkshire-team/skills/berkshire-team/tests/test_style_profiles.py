"""Verify optional, offline style and Macro/Quant data contracts."""

from decimal import Decimal, localcontext
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from style_profiles import (
    MACRO_FIELDS,
    get_style_profile,
    suggest_style_profiles,
    validate_macro_quant_check,
    validate_style_weights,
)


def missing_check():
    return {field: {"status": "missing", "note": "等待同口径资料"} for field in MACRO_FIELDS}


def available(**metrics):
    return {
        "status": "available",
        "as_of_date": "2026-11-30",
        "source": "test-fixture.json",
        "basis": "same-period test inputs",
        "note": "review with the next comparable disclosure",
        **metrics,
    }


class StyleProfileTests(unittest.TestCase):
    def test_default_keeps_all_core_archetypes_without_weights(self):
        profile = get_style_profile()
        self.assertEqual(profile["style"], "berkshire_core")
        self.assertEqual(profile["archetypes"], ("fcff", "capex", "roe", "epv"))
        self.assertEqual(profile["weight_factors"], ())
        self.assertEqual(validate_style_weights(), {})

    def test_query_does_not_mutate_defaults(self):
        profile = get_style_profile("quality_compounder")
        profile["archetypes"] = ()
        self.assertEqual(get_style_profile("quality_compounder")["archetypes"], ("fcff", "roe"))

    def test_suggestions_preserve_core_and_are_archetype_specific(self):
        suggestions = {
            "fcff": ("berkshire_core", "quality_compounder", "garp_expectation"),
            "capex": ("berkshire_core", "garp_expectation", "cyclical_special"),
            "roe": ("berkshire_core", "quality_compounder"),
            "epv": ("berkshire_core", "cyclical_special"),
        }
        for archetype, expected in suggestions.items():
            with self.subTest(archetype=archetype):
                self.assertEqual(suggest_style_profiles(archetype), expected)

    def test_unknown_profile_and_archetype_fail(self):
        with self.assertRaisesRegex(ValueError, "unknown style"):
            get_style_profile("momentum")
        with self.assertRaisesRegex(ValueError, "unknown economic archetype"):
            suggest_style_profiles("multiple")

    def test_core_rejects_nonempty_tactical_weights(self):
        with self.assertRaisesRegex(ValueError, "no tactical weights"):
            validate_style_weights(weights_pct={"fcf_conversion": 100})

    def test_omitted_and_empty_overlay_weights_are_allowed(self):
        self.assertEqual(validate_style_weights("quality_compounder"), {})
        self.assertEqual(validate_style_weights("quality_compounder", {}), {})
        with self.assertRaisesRegex(ValueError, "must be an object"):
            validate_style_weights("quality_compounder", [])

    def test_each_overlay_weight_set_has_exact_decimal_values(self):
        for style in ("quality_compounder", "garp_expectation", "cyclical_special"):
            with self.subTest(style=style):
                factors = get_style_profile(style)["weight_factors"]
                weights = dict(zip(factors, ("33.33", "66.67") if len(factors) == 2 else
                                   ("33.33", "33.33", "33.34")))
                expected = {name: Decimal(weight) for name, weight in weights.items()}
                self.assertEqual(validate_style_weights(style, weights), expected)

    def test_weight_keys_must_match_lens(self):
        for weights in (
            {"reinvestment_runway": 100},
            {"reinvestment_runway": 20, "fcf_conversion": 80, "crowding": 0},
        ):
            with self.subTest(weights=weights), self.assertRaisesRegex(ValueError, "cover exactly"):
                validate_style_weights("quality_compounder", weights)

    def test_weight_values_and_total_use_exact_decimal(self):
        for reinvestment, fcf, message in (
            ("NaN", 75, "finite"),
            ("Infinity", 75, "finite"),
            (True, 75, "Decimal"),
            (25.1, 75, "Decimal"),
            (-1, 101, "range"),
            ("25.000001", 75, "add to 100"),
            ("1e-200", 100, "add to 100"),
        ):
            with self.subTest(reinvestment=reinvestment), self.assertRaisesRegex(ValueError, message):
                validate_style_weights("quality_compounder", {
                    "reinvestment_runway": reinvestment,
                    "fcf_conversion": fcf,
                })

    def test_weight_sum_is_independent_of_callers_precision(self):
        with localcontext() as context:
            context.prec = 2
            weights = validate_style_weights("quality_compounder", {
                "reinvestment_runway": "99." + "9" * 80,
                "fcf_conversion": "1e-80",
            })
        self.assertEqual(weights["fcf_conversion"], Decimal("1e-80"))


class MacroQuantCheckTests(unittest.TestCase):
    def test_omission_and_fully_disclosed_gaps(self):
        self.assertIsNone(validate_macro_quant_check())
        data = missing_check()
        self.assertEqual(validate_macro_quant_check(data), data)

    def test_block_requires_all_four_named_observations(self):
        data = missing_check()
        del data["realized_vol_max_dd"]
        with self.assertRaisesRegex(ValueError, "cover exactly"):
            validate_macro_quant_check(data)
        with self.assertRaisesRegex(ValueError, "object or null"):
            validate_macro_quant_check([])

    def test_missing_observation_requires_note_and_no_synthetic_values(self):
        for payload in (
            {"status": "missing", "note": " "},
            {"status": "missing", "note": "缺披露", "short_interest_pct": "1"},
            {"status": "preliminary", "note": "缺资料"},
            None,
        ):
            data = dict(missing_check(), crowding_short_interest=payload)
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "crowding_short_interest"):
                validate_macro_quant_check(data)

    def test_available_data_requires_valid_date_source_and_basis(self):
        for field, invalid in (("as_of_date", "2026-02-29"), ("source", ""), ("basis", None)):
            correlation = available(correlation="-0.1")
            correlation[field] = invalid
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                validate_macro_quant_check(dict(missing_check(), portfolio_correlation_note=correlation))

    def test_signed_rate_and_fx_values_keep_precision(self):
        rate = available(rate_shock_bp=25, rate_impact_pct="-0.123456789012345678901",
                         fx_shock_pct="-3", fx_impact_pct="1.04")
        validated = validate_macro_quant_check(dict(missing_check(), rate_fx_sensitivity=rate))
        self.assertEqual(validated["rate_fx_sensitivity"]["rate_impact_pct"],
                         Decimal("-0.123456789012345678901"))
        self.assertEqual(validated["rate_fx_sensitivity"]["fx_shock_pct"], Decimal("-3"))

    def test_volatility_and_drawdown_ranges(self):
        vol = available(realized_vol_pct=180, realized_vol_percentile=100,
                        max_drawdown_pct=100, max_drawdown_percentile=0)
        validated = validate_macro_quant_check(dict(missing_check(), realized_vol_max_dd=vol))
        self.assertEqual(validated["realized_vol_max_dd"]["max_drawdown_pct"], Decimal(100))
        for key, bad in (("realized_vol_pct", -1), ("max_drawdown_pct", "-0.01"),
                         ("realized_vol_percentile", "100.01"), ("max_drawdown_percentile", "NaN")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                validate_macro_quant_check(dict(missing_check(), realized_vol_max_dd=dict(vol, **{key: bad})))

    def test_qualitative_correlation_can_omit_numerical_estimate(self):
        correlation = available()
        result = validate_macro_quant_check(dict(missing_check(), portfolio_correlation_note=correlation))
        self.assertNotIn("correlation", result["portfolio_correlation_note"])
        for value in ("-1", "1"):
            result = validate_macro_quant_check(
                dict(missing_check(), portfolio_correlation_note=dict(correlation, correlation=value))
            )
            self.assertEqual(result["portfolio_correlation_note"]["correlation"], Decimal(value))
        with self.assertRaisesRegex(ValueError, "correlation is out of range"):
            validate_macro_quant_check(
                dict(missing_check(), portfolio_correlation_note=dict(correlation, correlation="-1.1"))
            )

    def test_partial_crowding_observation_and_flag_enum(self):
        for flag, short in (("unknown", "110"), ("high", None)):
            crowding = available(crowding_flag=flag, short_interest_pct=short)
            validated = validate_macro_quant_check(dict(missing_check(), crowding_short_interest=crowding))
            expected = None if short is None else Decimal(short)
            self.assertEqual(validated["crowding_short_interest"]["short_interest_pct"], expected)
        for flag in ("unknown", "extreme"):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "crowding_short_interest"):
                validate_macro_quant_check(
                    dict(missing_check(), crowding_short_interest=available(crowding_flag=flag))
                )

    def test_non_finite_and_float_observations_are_rejected(self):
        for value in ("-Infinity", 0.5):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "fx_impact_pct"):
                validate_macro_quant_check(dict(missing_check(), rate_fx_sensitivity=available(
                    rate_shock_bp=25, rate_impact_pct="-0.1", fx_shock_pct="1", fx_impact_pct=value
                )))


if __name__ == "__main__":
    unittest.main()
