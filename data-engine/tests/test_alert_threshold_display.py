"""Compact alert labels do not change saved names, operators or values."""
from app.models import AlertRule
from app.services.alert_rule_service import _display_rule_name


def test_compact_label_is_localized_and_marks_rounded_data():
    rule = AlertRule(name="saved identity", rule_type="price_above",
                     condition={"operator": ">=", "value": "3.19591436"})
    assert _display_rule_name(rule, "MIND", "es") == "MIND: price_above >= ≈3,1959"
    assert _display_rule_name(rule, "MIND", "en") == "MIND: price_above >= ≈3.1959"
    assert rule.name == "saved identity"
    assert rule.condition["value"] == "3.19591436"


def test_exact_and_tiny_thresholds_are_not_relabelled_as_approximate_zero():
    rule = AlertRule(name="MIND: price_above > 0.000001", rule_type="price_above",
                     condition={"operator": ">", "value": "0.000001"})
    assert _display_rule_name(rule, "MIND", "es") == rule.name
    rule.condition = {"operator": ">", "value": "3.1959"}
    assert _display_rule_name(rule, "MIND", "es") == "MIND: price_above > 3,1959"
