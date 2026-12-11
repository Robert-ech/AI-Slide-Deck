from memo_metrics.result import Metric, Status, worst, ratio, missing


def m(value, status=Status.OK, flags=None):
    return Metric(value=value, unit="usd", status=status, formula="", inputs={},
                  sources=[], flags=list(flags or []), reason=None)


def test_worst_picks_most_severe():
    assert worst(m(1, Status.OK), m(2, Status.ESTIMATED)) == Status.ESTIMATED


def test_ratio_ok():
    r = ratio(m(300), m(100), unit="x", formula="a / b", num_name="a", den_name="b")
    assert r.value == 3.0 and r.status == Status.OK and r.inputs == {"a": 300, "b": 100}


def test_ratio_negative_denominator_not_meaningful():
    assert ratio(m(300), m(-5), unit="x", formula="", num_name="a", den_name="b").status == Status.NOT_MEANINGFUL


def test_ratio_missing_input_unavailable_keeps_reason():
    r = ratio(m(300), missing("usd", "", "ebitda: D&A not reported FY2025"), unit="x", formula="",
              num_name="a", den_name="b")
    assert r.status == Status.UNAVAILABLE and r.value is None and "D&A" in r.reason


def test_ratio_propagates_estimated_and_flags():
    r = ratio(m(10, Status.ESTIMATED, flags=["interest_paid_fallback"]), m(5), unit="x", formula="",
              num_name="a", den_name="b")
    assert r.status == Status.ESTIMATED and "interest_paid_fallback" in r.flags


def test_status_str_is_lowercase_name():
    assert str(Status.NOT_MEANINGFUL) == "not_meaningful"


def test_config_tags_cover_pull_items():
    from memo_metrics.config import TAGS, Config
    assert TAGS["shares_outstanding"] == ["EntityCommonStockSharesOutstanding"]
    assert TAGS["net_income"][0] == "NetIncomeLoss"
    assert Config().fccr_reference == 1.20 and Config().leverage_max is None
