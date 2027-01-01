from types import SimpleNamespace

import pytest

from lumos import jev, store


@pytest.mark.parametrize(
    ("enough", "agrees", "conflicts", "expected"),
    [
        (0.9, 0.9, 0.1, "supported"),
        (0.9, 0.1, 0.9, "contradicted"),
        (0.1, 0.1, 0.9, "contradicted"),
        (0.9, 0.1, 0.6, "unclear"),  # not sure enough to accuse anyone
        (0.1, 0.1, 0.1, "no data"),
        (0.9, 0.2, 0.2, "unclear"),
    ],
)
def test_verdict(enough, agrees, conflicts, expected):
    answer = {"enough": enough, "agrees": agrees, "conflicts": conflicts}
    assert jev.verdict(answer) == expected


class Client:
    def __init__(self):
        self.asked = []

    def system_one(self, material, questions, model):
        self.asked.append(material)
        if material == "bad":
            raise ValueError("no answer")
        return SimpleNamespace(
            answers={name: SimpleNamespace(noul=0.8) for name in questions},
            usage=SimpleNamespace(input_tokens=1_000),
        )


QUESTIONS = {"yes": ("Is it so?", "It is", "It is not")}


def test_answers_are_saved_and_not_paid_twice(tmp_path):
    client = Client()
    judge = jev.Jev(client, store.open_db(tmp_path))
    assert judge.ask([("a", QUESTIONS), ("b", QUESTIONS), ("a", QUESTIONS)]) == [{"yes": 0.8}] * 3
    judge.ask([("a", QUESTIONS)])
    assert sorted(client.asked) == ["a", "b"]
    assert judge.spent == pytest.approx(2_000 * jev.PRICE)


def test_good_answers_are_kept_when_one_fails(tmp_path):
    client = Client()
    judge = jev.Jev(client, store.open_db(tmp_path))
    with pytest.raises(ValueError):
        judge.ask([("bad", QUESTIONS), ("a", QUESTIONS)])
    judge.ask([("a", QUESTIONS)])
    assert client.asked.count("a") == 1


@pytest.mark.parametrize(
    ("worse", "over", "still", "expected"),
    [
        (0.9, 0.1, 0.9, "got worse"),
        (0.7, 0.1, 0.9, "still true"),  # not sure enough to say that it got worse
        (0.7, 0.1, 0.2, "unclear"),
        (0.1, 0.9, 0.1, "resolved"),
        (0.1, 0.6, 0.1, "unclear"),
        (0.1, 0.8, 0.7, "still true"),  # one part is over and another is not
        (0.95, 0.9, 0.1, "got worse"),
    ],
)
def test_what_became_of_a_finding(worse, over, still, expected):
    answer = {"worse": worse, "over": over, "still": still}
    assert jev.follow_up(answer) == expected


def test_the_questions_about_a_10q_do_not_ask_about_a_year():
    assert jev.LATER_CHECKS.keys() == jev.CHECKS.keys()
    asked = str([question for _, *question in jev.LATER_CHECKS.values()])
    assert "`months` up to `year_end`" in asked
    assert "year of this report" not in asked and "year that ended" not in asked
