from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from lumos import LumosError, haiku


def brain(stop="tool_use", text="", **usage):
    counted = dict.fromkeys(
        ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"),
        0,
    )
    answer = SimpleNamespace(
        stop_reason=stop,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(**counted | usage),
    )
    stream = SimpleNamespace(get_final_message=lambda: answer)
    client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **_: nullcontext(stream)))
    return haiku.Haiku(client)


def test_cost_with_and_without_the_cache():
    one = brain(input_tokens=1_000, output_tokens=2_000, cache_read_input_tokens=50_000)
    one.reply("", [], [])
    assert one.spent == pytest.approx((1_000 * 0.10 + 5_000 * 0.10 + 2_000 * 0.50) / 1e6)


def test_long_prompts_cost_more():
    one = brain(input_tokens=1_000, cache_creation_input_tokens=100_000, output_tokens=100)
    one.reply("", [], [])
    assert one.spent == pytest.approx((1_000 * 0.50 + 125_000 * 0.50 + 100 * 2.50) / 1e6)


def test_a_refusal_is_reported():
    with pytest.raises(LumosError, match="declined"):
        brain("refusal").reply("", [], [])


def test_the_second_look_never_accuses_without_an_answer():
    assert brain("max_tokens").second_look("", "", "", [])["verdict"] == "unclear"


@pytest.mark.parametrize(
    ("told", "both", "verdict"),
    [
        ("false", "false", "contradicted"),
        ("true", "false", "told nearby"),
        ("false", "true", "unclear"),
        ("true", "true", "unclear"),
    ],
)
def test_the_second_look_has_three_results(told, both, verdict):
    said = f'{{"reason": "x", "reader_is_told": {told}, "both_true": {both}}}'
    assert brain("end_turn", said).second_look("", "", "", [])["verdict"] == verdict


def test_the_mildest_of_three_looks_counts():
    one = brain("end_turn")
    looks = iter(["contradicted", "told nearby", "contradicted", "never asked"])
    one._look = lambda request: {"verdict": next(looks), "reason": ""}
    assert one.second_look("", "", "", [])["verdict"] == "told nearby"
    looks = iter(["contradicted", "unclear"])  # an innocent explanation ends it at once
    assert one.second_look("", "", "", [])["verdict"] == "unclear"
