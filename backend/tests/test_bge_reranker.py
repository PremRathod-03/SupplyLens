"""Fast unit coverage for the local cross-encoder provider boundary."""

from __future__ import annotations

from contextlib import nullcontext
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from app.providers.local import bge_reranker
from app.providers.local.bge_reranker import (
    MODEL_NAME,
    MODEL_REVISION,
    RERANKER_MAX_LENGTH,
    RERANKER_MODEL_REVISION,
    BGEReranker,
    RerankerTimeoutError,
)


class FakeMask:
    def __init__(self, counts: list[int]) -> None:
        self.counts = counts

    def sum(self, _axis: int) -> FakeMask:
        return self

    def tolist(self) -> list[int]:
        return self.counts

    def to(self, _device: str) -> FakeMask:
        return self


class FakeLogits:
    def __init__(self, values: list[float]) -> None:
        self.values = values

    def reshape(self, _size: int) -> FakeLogits:
        return self

    def cpu(self) -> FakeLogits:
        return self

    def tolist(self) -> list[float]:
        return self.values


class FakeTokenizer:
    model_max_length = 512

    def __init__(self, counts: list[int] | None = None) -> None:
        self.counts = counts
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> dict[str, FakeMask]:
        self.calls.append((args, kwargs))
        count = len(args[0])
        counts = self.counts or [12] * count
        if len(counts) != count:
            counts = [12] * count
        return {"attention_mask": FakeMask(counts)}


class FakeModel:
    config = SimpleNamespace(max_position_embeddings=514, num_labels=1)

    def __init__(self) -> None:
        self.batch_sizes: list[int] = []

    def to(self, _device: str) -> FakeModel:
        return self

    def eval(self) -> None:
        return None

    def __call__(self, **encoded: FakeMask) -> SimpleNamespace:
        size = len(encoded["attention_mask"].counts)
        self.batch_sizes.append(size)
        # Strictly decreasing passage quality makes ordering behavior explicit.
        values = [float(-len(self.batch_sizes) * 10 - index) for index in range(size)]
        return SimpleNamespace(logits=FakeLogits(values))


def install_transformer_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    tokenizer: FakeTokenizer | None = None,
    model: FakeModel | None = None,
) -> tuple[FakeTokenizer, FakeModel, list[dict[str, Any]], list[dict[str, Any]]]:
    tokenizer = tokenizer or FakeTokenizer()
    model = model or FakeModel()
    tokenizer_loads: list[dict[str, Any]] = []
    model_loads: list[dict[str, Any]] = []

    class FakeTokenizerFactory:
        @staticmethod
        def from_pretrained(model_name: str, **kwargs: Any) -> FakeTokenizer:
            tokenizer_loads.append({"model_name": model_name, **kwargs})
            return tokenizer

    class FakeModelFactory:
        @staticmethod
        def from_pretrained(model_name: str, **kwargs: Any) -> FakeModel:
            model_loads.append({"model_name": model_name, **kwargs})
            return model

    fake_transformers = ModuleType("transformers")
    fake_transformers.AutoTokenizer = FakeTokenizerFactory  # type: ignore[attr-defined]
    fake_transformers.AutoModelForSequenceClassification = FakeModelFactory  # type: ignore[attr-defined]
    fake_torch = ModuleType("torch")
    fake_torch.inference_mode = nullcontext  # type: ignore[attr-defined]
    monkeypatch.setitem(__import__("sys").modules, "transformers", fake_transformers)
    monkeypatch.setitem(__import__("sys").modules, "torch", fake_torch)
    return tokenizer, model, tokenizer_loads, model_loads


def test_scores_are_raw_logits_in_input_order_and_model_is_loaded_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tokenizer, model, tokenizer_loads, model_loads = install_transformer_fakes(
        monkeypatch
    )
    provider = BGEReranker(batch_size=99)

    scores = provider.score_pairs(
        "Which passage answers this question?", [f"passage {i}" for i in range(5)]
    )
    provider.score_pairs("another query", ["more evidence"])

    assert scores == [-10.0, -11.0, -12.0, -13.0, -20.0]
    assert model.batch_sizes == [4, 1, 1]
    assert len(tokenizer_loads) == len(model_loads) == 1
    assert tokenizer_loads[0] == {
        "model_name": MODEL_NAME,
        "revision": MODEL_REVISION,
        "use_fast": True,
    }
    assert model_loads[0] == {
        "model_name": MODEL_NAME,
        "revision": MODEL_REVISION,
        "use_safetensors": True,
    }
    assert tokenizer.calls[0][1]["truncation"] is False
    assert provider.metadata.model_revision == RERANKER_MODEL_REVISION
    assert provider.metadata.max_tokens == RERANKER_MAX_LENGTH == 512
    assert provider.metadata.score_kind == "raw_relevance_logit"
    assert provider.metadata.device == "cpu"
    assert provider.metadata.batch_size == 4


def test_token_limit_rejects_pair_without_silent_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tokenizer = FakeTokenizer(counts=[513])
    install_transformer_fakes(monkeypatch, tokenizer=tokenizer)
    provider = BGEReranker()

    with pytest.raises(ValueError, match="exceeds the verified token limit"):
        provider.score_pairs("query", ["critical financial evidence"])

    assert tokenizer.calls[0][1]["truncation"] is False


def test_empty_candidates_do_not_load_model(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_transformers = ModuleType("transformers")
    monkeypatch.setitem(__import__("sys").modules, "transformers", fake_transformers)
    provider = BGEReranker()

    assert provider.score_pairs("query", []) == []
    assert provider._model is None


def test_deadline_is_checked_before_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    # If the deadline check regresses, attempting a model load would require a
    # network fetch; an empty fake module makes that failure immediate.
    fake_transformers = ModuleType("transformers")
    monkeypatch.setitem(__import__("sys").modules, "transformers", fake_transformers)
    provider = BGEReranker()
    moments = iter((5.0, 5.002))
    monkeypatch.setattr(bge_reranker.time, "monotonic", lambda: next(moments))

    with pytest.raises(RerankerTimeoutError, match="deadline exceeded"):
        provider.score_pairs("query", ["passage"], timeout_seconds=0.001)

    assert provider._model is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"device": "mps"},
        {"batch_size": 0},
        {"timeout_seconds": 0},
    ],
)
def test_invalid_configuration_is_rejected(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        BGEReranker(**kwargs)
