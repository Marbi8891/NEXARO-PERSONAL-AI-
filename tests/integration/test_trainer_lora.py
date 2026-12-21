"""Entrenamiento LoRA REAL con torch + transformers + peft (ADR-TRAIN-004).

Se omite si no están instalados (solo van en la imagen del trainer). Usa un Qwen2 diminuto con
pesos aleatorios y un tokenizer entrenado aquí: la misma arquitectura y el mismo camino de código
que Qwen2.5 1.5B, en segundos y sin descargar nada.

    pip install -r requirements/trainer.txt torch && pytest tests/integration/test_trainer_lora.py
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
peft = pytest.importorskip("peft")
tokenizers = pytest.importorskip("tokenizers")

from nexaro_trainer import lora, runner  # noqa: E402
from nexaro_training import protocol  # noqa: E402

CHATML = (
    "{% for m in messages %}<|im_start|>{{ m['role'] }}\n{{ m['content'] }}<|im_end|>\n"
    "{% endfor %}{% if add_generation_prompt %}<|im_start|>assistant\n{% endif %}"
)


def tiny_base(path: Path) -> None:
    from tokenizers import Tokenizer, models, pre_tokenizers, trainers
    from transformers import AutoModelForCausalLM, PreTrainedTokenizerFast, Qwen2Config

    corpus = [f"user assistant system pregunta respuesta número {i}" for i in range(50)]
    tok = Tokenizer(models.BPE(unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.ByteLevel()
    tok.train_from_iterator(
        corpus,
        trainers.BpeTrainer(
            vocab_size=400,
            special_tokens=["[UNK]", "<|im_start|>", "<|im_end|>", "<|endoftext|>"],
            initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),
        ),
    )
    fast = PreTrainedTokenizerFast(
        tokenizer_object=tok, eos_token="<|im_end|>", pad_token="<|endoftext|>", unk_token="[UNK]"
    )
    fast.chat_template = CHATML
    fast.save_pretrained(path)
    config = Qwen2Config(
        vocab_size=len(fast),
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=2,
        max_position_embeddings=256,
    )
    AutoModelForCausalLM.from_config(config).save_pretrained(path)


def job(root: Path, records: int, params: dict[str, Any]) -> Path:
    data = root / "datasets" / "d1" / "v0001.jsonl"
    data.parent.mkdir(parents=True)
    lines = [
        json.dumps(
            {
                "messages": [
                    {"role": "user", "content": f"pregunta número {i}"},
                    {"role": "assistant", "content": f"respuesta número {i}"},
                ]
            },
            separators=(",", ":"),
        )
        + "\n"
        for i in range(records)
    ]
    data.write_text("".join(lines))
    folder = protocol.job_dir(root, "job-1")
    folder.mkdir(parents=True)
    protocol.write_json(
        folder / "job.json",
        {
            "format": protocol.JOB_FORMAT,
            "id": "job-1",
            "dataset": {
                "storage_path": "datasets/d1/v0001.jsonl",
                "sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
            },
            "base_model": {"id": "tiny-qwen2"},
            "params": protocol.params(params),
        },
    )
    return folder


def test_real_lora_training_produces_a_loadable_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models, root = tmp_path / "models", tmp_path / "training"
    tiny_base(models / "tiny-qwen2")
    folder = job(root, 60, {"max_steps": 6, "grad_accum": 2, "max_seq_len": 64, "lora_r": 4})
    monkeypatch.setenv("TRAINER_THREADS", "1")

    [result] = runner.run(root, models, train=lora.train, run_all=True)

    assert result["status"] == "succeeded", result.get("error")
    metrics = result["metrics"]
    assert metrics["steps"] == 6 and metrics["train_examples"] > 30
    assert metrics["trainable_params"] > 0 and metrics["train_loss"] > 0
    assert "eval_loss" in metrics and metrics["val_examples"] > 0
    # Puerta de ADR-TRAIN-005: pérdida en test con y sin el adaptador, sobre el mismo modelo.
    assert metrics["test_examples"] > 0
    assert metrics["test_loss"] > 0 and metrics["base_test_loss"] > 0
    adapter = folder / "adapter"
    assert (adapter / "adapter_config.json").is_file()
    assert (adapter / "adapter_model.safetensors").is_file()
    assert not (folder / "work").exists()

    # El adaptador se carga sobre el modelo base y genera.
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(adapter)
    base = AutoModelForCausalLM.from_pretrained(models / "tiny-qwen2")
    model = PeftModel.from_pretrained(base, adapter)
    prompt = tokenizer.apply_chat_template(
        [{"role": "user", "content": "pregunta número 1"}],
        tokenize=False,
        add_generation_prompt=True,
    )
    ids = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
    out = model.generate(**ids, max_new_tokens=4, do_sample=False)
    assert out.shape[1] > ids["input_ids"].shape[1]


def test_too_large_base_models_are_refused_before_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models, root = tmp_path / "models", tmp_path / "training"
    tiny_base(models / "tiny-qwen2")
    job(root, 10, {"max_steps": 1})
    monkeypatch.setenv("TRAINER_MAX_PARAMS_B", "0.000001")
    [result] = runner.run(root, models, train=lora.train, run_all=True)
    assert result["status"] == "failed" and "TRAINER_MAX_PARAMS_B" in result["error"]


def test_missing_base_model_points_to_trainer_fetch(tmp_path: Path) -> None:
    root = tmp_path / "training"
    job(root, 10, {"max_steps": 1})
    [result] = runner.run(root, tmp_path / "models", train=lora.train, run_all=True)
    assert result["status"] == "failed" and "trainer-fetch" in result["error"]


@pytest.mark.skipif(
    not os.environ.get("LLAMA_CPP_DIR"),
    reason="sin LLAMA_CPP_DIR (conversor de llama.cpp; va en la imagen del trainer)",
)
def test_real_gguf_export_is_a_lora_adapter_for_ollama(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-TRAIN-005: el GGUF que sale del trainer es un adaptador LoRA de la misma arquitectura."""
    gguf = pytest.importorskip("gguf")
    from nexaro_trainer import export

    models, root = tmp_path / "models", tmp_path / "training"
    tiny_base(models / "tiny-qwen2")
    folder = job(root, 30, {"max_steps": 2, "grad_accum": 1, "max_seq_len": 64, "lora_r": 4})
    monkeypatch.setenv("TRAINER_THREADS", "1")

    [result] = runner.run(root, models, train=lora.train, run_all=True, export=export.export_gguf)

    assert result["status"] == "succeeded", result.get("error")
    assert "gguf_error" not in result["metrics"], result["metrics"].get("gguf_error")
    info = result["metrics"]["gguf"]
    path = folder / info["file"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == info["sha256"]
    reader = gguf.GGUFReader(path)

    def field(key: str) -> str:
        part = reader.fields[key]
        return bytes(part.parts[part.data[0]]).decode()

    assert field("general.type") == "adapter" and field("adapter.type") == "lora"
    assert field("general.architecture") == "qwen2"
    assert {t.name.rsplit(".", 1)[1] for t in reader.tensors} == {"lora_a", "lora_b"}
