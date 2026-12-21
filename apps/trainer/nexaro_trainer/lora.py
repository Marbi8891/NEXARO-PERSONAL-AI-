"""Entrenamiento LoRA en CPU con transformers + peft (ADR-TRAIN-004).

Objetivo de este incremento: VALIDAR el pipeline completo con Qwen2.5 1.5B en el equipo de
ejecución (CPU, sin GPU). Fusionar el adaptador, convertir a GGUF y publicarlo en Ollama llega con
el registro de modelos (incremento 6).

Decisiones de rendimiento:
- float32 en CPU: bf16 en CPUs sin AMX es más lento y menos estable.
- Solo se calcula la pérdida sobre la ÚLTIMA respuesta del assistant (el resto de la conversación
  es contexto). Así el modelo aprende a responder, no a repetir preguntas.
- Lote 1 + acumulación de gradiente: memoria constante, independiente del tamaño del dataset.
- Sin checkpoints intermedios (save_strategy="no"): en CPU, escribir 6 GB por checkpoint cuesta
  más que repetir un trabajo corto.
"""

import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from nexaro_training.splits import iter_split

# Proyecciones de atención de Qwen2 / Llama: estándar para LoRA y suficiente para validar.
TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj"]


def model_size_b(base_dir: Path) -> float:
    """Miles de millones de parámetros, estimados por el tamaño de los pesos (16 bits por
    parámetro; con pesos en float32 sobrestima, lo que deja el límite del lado seguro)."""
    total = sum(p.stat().st_size for p in base_dir.glob("*.safetensors"))
    return total / 2 / 1e9


def encode(tokenizer: Any, records: Iterable[dict[str, Any]], max_len: int) -> tuple[list, int]:
    """Ejemplos tokenizados con `labels` = -100 salvo en la última respuesta. Devuelve también
    cuántos registros se omiten porque el contexto no deja sitio a la respuesta."""
    examples, skipped = [], 0
    for record in records:
        messages = record["messages"]
        full = tokenizer.apply_chat_template(messages, tokenize=False)
        prompt = tokenizer.apply_chat_template(
            messages[:-1], tokenize=False, add_generation_prompt=True
        )
        if not full.startswith(prompt):  # plantilla rara: no se puede separar la respuesta
            skipped += 1
            continue
        prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
        answer_ids = tokenizer(full[len(prompt) :], add_special_tokens=False)["input_ids"]
        if len(prompt_ids) >= max_len or not answer_ids:
            skipped += 1
            continue
        input_ids = (prompt_ids + answer_ids)[:max_len]
        labels = ([-100] * len(prompt_ids) + answer_ids)[:max_len]
        examples.append({"input_ids": input_ids, "labels": labels})
    return examples, skipped


def collate(pad_id: int) -> Callable[[list[dict[str, list[int]]]], dict[str, Any]]:
    import torch

    def _collate(batch: list[dict[str, list[int]]]) -> dict[str, Any]:
        width = max(len(item["input_ids"]) for item in batch)
        ids, labels, mask = [], [], []
        for item in batch:
            pad = width - len(item["input_ids"])
            ids.append(item["input_ids"] + [pad_id] * pad)
            labels.append(item["labels"] + [-100] * pad)
            mask.append([1] * len(item["input_ids"]) + [0] * pad)
        return {
            "input_ids": torch.tensor(ids),
            "labels": torch.tensor(labels),
            "attention_mask": torch.tensor(mask),
        }

    return _collate


def train(
    *,
    spec: dict[str, Any],
    params: dict[str, Any],
    data_root: Path,
    base_dir: Path,
    out_dir: Path,
    progress: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        Trainer,
        TrainerCallback,
        TrainingArguments,
        set_seed,
    )

    if not (base_dir / "config.json").is_file():
        raise FileNotFoundError(
            f"No está el modelo base {base_dir.name}: descárgalo con el servicio trainer-fetch"
        )
    limit = float(os.environ.get("TRAINER_MAX_PARAMS_B", "2"))
    size = model_size_b(base_dir)
    if size > limit:
        raise ValueError(
            f"{base_dir.name} (~{size:.1f}B) supera TRAINER_MAX_PARAMS_B={limit}: en CPU solo se"
            " validan modelos pequeños; el 7B necesita GPU"
        )
    threads = int(os.environ.get("TRAINER_THREADS") or os.cpu_count() or 1)
    torch.set_num_threads(threads)
    set_seed(params["seed"])

    # Carpeta local sin red (local_files_only): la revisión la fija trainer-fetch, no se descarga.
    tokenizer = AutoTokenizer.from_pretrained(base_dir, local_files_only=True)  # nosec B615
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    storage = spec["dataset"]["storage_path"]
    max_len = params["max_seq_len"]
    train_set, skipped = encode(tokenizer, iter_split(data_root, storage, "train"), max_len)
    val_set, val_skipped = encode(tokenizer, iter_split(data_root, storage, "val"), max_len)
    if not train_set:
        raise ValueError("Ningún ejemplo de entrenamiento cabe en max_seq_len")

    model = AutoModelForCausalLM.from_pretrained(  # nosec B615 - carpeta local, sin red
        base_dir, local_files_only=True, dtype=torch.float32
    )
    model = get_peft_model(
        model,
        LoraConfig(
            r=params["lora_r"],
            lora_alpha=params["lora_alpha"],
            lora_dropout=params["lora_dropout"],
            target_modules=TARGET_MODULES,
            task_type="CAUSAL_LM",
        ),
    )
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    started = time.monotonic()

    class Progress(TrainerCallback):
        def on_log(self, args: Any, state: Any, control: Any, **kwargs: Any) -> None:
            progress(
                {
                    "step": state.global_step,
                    "max_steps": state.max_steps,
                    "loss": (kwargs.get("logs") or {}).get("loss"),
                    "elapsed_s": round(time.monotonic() - started),
                }
            )

    args = TrainingArguments(
        output_dir=str(out_dir.parent / "work"),
        per_device_train_batch_size=params["batch_size"],
        gradient_accumulation_steps=params["grad_accum"],
        num_train_epochs=params["epochs"],
        max_steps=params["max_steps"] or -1,
        learning_rate=params["learning_rate"],
        logging_steps=5,
        save_strategy="no",
        eval_strategy="no",
        report_to=[],
        use_cpu=True,
        seed=params["seed"],
        dataloader_num_workers=0,
        remove_unused_columns=False,
    )
    trainer = Trainer(
        model=model,
        args=args,
        train_dataset=train_set,
        eval_dataset=val_set or None,
        data_collator=collate(tokenizer.pad_token_id),
        callbacks=[Progress()],
    )
    result = trainer.train()
    metrics: dict[str, Any] = {
        "train_loss": round(float(result.training_loss), 4),
        "steps": result.global_step,
        "train_examples": len(train_set),
        "val_examples": len(val_set),
        "skipped": skipped + val_skipped,
        "trainable_params": trainable,
        "base_size_b": round(size, 2),
        "threads": threads,
        "duration_s": round(time.monotonic() - started),
    }
    if val_set:
        metrics["eval_loss"] = round(float(trainer.evaluate()["eval_loss"]), 4)
    # Pérdida en test del adaptador frente al modelo base sin él (ADR-TRAIN-005: puerta de
    # aprobación). Mismo modelo en memoria: disable_adapter() no duplica los pesos.
    test_set, _ = encode(tokenizer, iter_split(data_root, storage, "test"), max_len)
    if test_set:
        metrics["test_examples"] = len(test_set)
        metrics["test_loss"] = round(float(trainer.evaluate(test_set)["eval_loss"]), 4)
        with model.disable_adapter():
            base_loss = trainer.evaluate(test_set)["eval_loss"]
        metrics["base_test_loss"] = round(float(base_loss), 4)
    model.save_pretrained(out_dir)
    tokenizer.save_pretrained(out_dir)
    return metrics
