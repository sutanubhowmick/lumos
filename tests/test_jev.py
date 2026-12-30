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
