"""NEXARO Learning Engine 1.0: contextual LinUCB and explicit feedback."""
from __future__ import annotations

import json
import math
import sqlite3
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

TASKS = (
    "cybersecurity", "coding", "data", "science",
    "research", "writing", "reasoning", "general",
)
FEATURES = len(TASKS) + 2
DEFAULT_ALPHA = 0.25
MIN_PUBLISH_OBSERVATIONS = 5


def context_vector(task: str, confidence: float, mixed: bool) -> list[float]:
    if task not in TASKS:
        raise ValueError("Tarea desconocida")
    if not math.isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError("La confianza debe estar entre 0 y 1")
    return [float(name == task) for name in TASKS] + [float(confidence), float(mixed)]


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    size = len(vector)
    work = [[*matrix[i], float(vector[i])] for i in range(size)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda row: abs(work[row][col]))
        if abs(work[pivot][col]) < 1e-12:
            raise ValueError("Matriz LinUCB singular")
        work[col], work[pivot] = work[pivot], work[col]
        divisor = work[col][col]
        work[col] = [value / divisor for value in work[col]]
        for row in range(size):
            if row == col:
                continue
            factor = work[row][col]
            if factor:
                work[row] = [work[row][i] - factor * work[col][i] for i in range(size + 1)]
    return [work[i][-1] for i in range(size)]


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


@dataclass
class _Arm:
    matrix: list[list[float]]
    vector: list[float]

    @classmethod
    def empty(cls) -> _Arm:
        return cls(
            [[1.0 if row == col else 0.0 for col in range(FEATURES)] for row in range(FEATURES)],
            [0.0] * FEATURES,
        )


class LinUCB:
    """LinUCB disjunto: un modelo lineal independiente por modelo candidato."""
    def __init__(self, alpha: float = DEFAULT_ALPHA, arms: dict[str, _Arm] | None = None):
        if not math.isfinite(alpha) or not 0 <= alpha <= 2:
            raise ValueError("alpha fuera de rango")
        self.alpha = alpha
        self.arms = arms or {}

    def score(self, model: str, features: list[float]) -> float:
        if len(features) != FEATURES or not all(math.isfinite(v) for v in features):
            raise ValueError("Vector de características inválido")
        arm = self.arms.setdefault(model, _Arm.empty())
        theta = _solve(arm.matrix, arm.vector)
        uncertainty = _solve(arm.matrix, features)
        return _dot(theta, features) + self.alpha * math.sqrt(max(0.0, _dot(features, uncertainty)))

    def choose(self, candidates: Sequence[str], features: list[float]) -> str:
        if not candidates:
            raise ValueError("Se necesita al menos un candidato")
        return max(candidates, key=lambda model: self.score(model, features))

    def update(self, model: str, features: list[float], reward: float) -> None:
        if not model or len(features) != FEATURES:
            raise ValueError("Observación LinUCB inválida")
        if not math.isfinite(reward) or not 0 <= reward <= 1:
            raise ValueError("La recompensa debe estar entre 0 y 1")
        if not all(math.isfinite(v) for v in features):
            raise ValueError("Vector de características inválido")
        arm = self.arms.setdefault(model, _Arm.empty())
        for row in range(FEATURES):
            arm.vector[row] += reward * features[row]
            for col in range(FEATURES):
                arm.matrix[row][col] += features[row] * features[col]

    def to_dict(self) -> dict[str, Any]:
        return {
            "algorithm": "linucb-disjoint-v1",
            "feature_count": FEATURES,
            "alpha": self.alpha,
            "arms": {
                name: {"matrix": arm.matrix, "vector": arm.vector}
                for name, arm in self.arms.items()
            },
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> LinUCB:
        if (
            payload.get("algorithm") != "linucb-disjoint-v1"
            or payload.get("feature_count") != FEATURES
        ):
            raise ValueError("Versión o dimensión de política LinUCB incompatible")
        arms: dict[str, _Arm] = {}
        for name, data in payload.get("arms", {}).items():
            matrix, vector = data["matrix"], data["vector"]
            if (
                len(matrix) != FEATURES
                or any(len(row) != FEATURES for row in matrix)
                or len(vector) != FEATURES
            ):
                raise ValueError("Matriz de política inválida")
            arms[str(name)] = _Arm(
                [[float(value) for value in row] for row in matrix],
                [float(value) for value in vector],
            )
        return cls(float(payload["alpha"]), arms)


@dataclass(frozen=True)
class LearningDecision:
    decision_id: str
    selected_model: str
    fallbacks: tuple[str, ...]
    applied: bool
    policy_version: int


def init_learning_schema(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS learning_decisions (
            decision_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
            task TEXT NOT NULL CHECK (task IN (
                'cybersecurity','coding','data','science',
                'research','writing','reasoning','general'
            )),
            features_json TEXT NOT NULL, candidates_json TEXT NOT NULL,
            baseline_model TEXT NOT NULL, selected_model TEXT NOT NULL,
            feedback_rating INTEGER CHECK (feedback_rating BETWEEN 1 AND 5),
            reward REAL CHECK (reward BETWEEN 0.0 AND 1.0),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
            feedback_at TEXT
        )
    """)
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_learning_decisions_user "
        "ON learning_decisions(user_id, created_at)"
    )
    db.execute("""
        CREATE TABLE IF NOT EXISTS learning_policy (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            version INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL CHECK (status IN ('collecting','candidate','active','disabled')),
            alpha REAL NOT NULL DEFAULT 0.25, observations INTEGER NOT NULL DEFAULT 0,
            policy_json TEXT NOT NULL DEFAULT '{}', trained_at TEXT,
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
        )
    """)
    db.execute(
        "INSERT OR IGNORE INTO learning_policy(id,status,policy_json) "
        "VALUES (1,'collecting','{}')"
    )


class LearningStore:
    def __init__(self, database: Any):
        self.database = database

    def _policy(self, db: sqlite3.Connection) -> sqlite3.Row:
        row = db.execute("SELECT * FROM learning_policy WHERE id=1").fetchone()
        if row is None:
            init_learning_schema(db)
            row = db.execute("SELECT * FROM learning_policy WHERE id=1").fetchone()
        return row

    def decide(self, *, user_id: str, task: str, confidence: float, mixed: bool,
               candidates: Sequence[str], baseline_model: str) -> LearningDecision:
        if not candidates or baseline_model not in candidates:
            raise ValueError("Candidatos del router inválidos")
        features = context_vector(task, confidence, mixed)
        decision_id = str(uuid.uuid4())
        with self.database.connect() as db:
            policy = self._policy(db)
            version, selected, applied = int(policy["version"]), baseline_model, False
            if policy["status"] == "active":
                try:
                    model = LinUCB.from_dict(json.loads(policy["policy_json"]))
                    selected = model.choose(candidates, features)
                    applied = True
                except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                    selected = baseline_model
            db.execute("""
                INSERT INTO learning_decisions(
                    decision_id,user_id,task,features_json,candidates_json,
                    baseline_model,selected_model
                ) VALUES (?,?,?,?,?,?,?)
            """, (decision_id,user_id,task,json.dumps(features,separators=(",",":")),
                  json.dumps(list(candidates),separators=(",",":")),baseline_model,selected))
        ordered = [selected, *(name for name in candidates if name != selected)]
        return LearningDecision(decision_id, selected, tuple(ordered[1:]), applied, version)

    def feedback(self, *, decision_id: str, user_id: str, rating: int) -> bool:
        if not 1 <= rating <= 5:
            raise ValueError("La valoración debe estar entre 1 y 5")
        with self.database.connect() as db:
            cursor = db.execute("""
                UPDATE learning_decisions SET feedback_rating=?, reward=?,
                    feedback_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')
                WHERE decision_id=? AND user_id=? AND feedback_rating IS NULL
            """, (rating,(rating-1)/4.0,decision_id,user_id))
        return cursor.rowcount == 1

    def train(self) -> dict[str, Any]:
        with self.database.connect() as db:
            rows = db.execute("""
                SELECT features_json,selected_model,reward FROM learning_decisions
                WHERE reward IS NOT NULL ORDER BY feedback_at,decision_id
            """).fetchall()
            policy = self._policy(db)
            version, alpha = int(policy["version"])+1, float(policy["alpha"])
            model = LinUCB(alpha)
            for row in rows:
                model.update(str(row["selected_model"]),
                             [float(v) for v in json.loads(row["features_json"])],
                             float(row["reward"]))
            status = "candidate" if rows else "collecting"
            db.execute("""
                UPDATE learning_policy SET version=?,status=?,observations=?,policy_json=?,
                    trained_at=strftime('%Y-%m-%dT%H:%M:%SZ','now'),
                    updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=1
            """,
                (
                    version,
                    status,
                    len(rows),
                    json.dumps(model.to_dict(), separators=(",", ":"), allow_nan=False),
                ),
            )
        return {"version":version,"status":status,"observations":len(rows),
                "publishable":len(rows)>=MIN_PUBLISH_OBSERVATIONS}

    def publish(self) -> dict[str, Any]:
        with self.database.connect() as db:
            policy = self._policy(db)
            if policy["status"] != "candidate":
                raise ValueError("Primero hay que entrenar una política candidata")
            if int(policy["observations"]) < MIN_PUBLISH_OBSERVATIONS:
                raise ValueError(f"Se necesitan al menos {MIN_PUBLISH_OBSERVATIONS} valoraciones")
            db.execute(
                "UPDATE learning_policy SET status='active', "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=1"
            )
        return self.status()

    def disable(self) -> dict[str, Any]:
        with self.database.connect() as db:
            db.execute(
                "UPDATE learning_policy SET status='disabled', "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=1"
            )
        return self.status()

    def status(self) -> dict[str, Any]:
        with self.database.connect() as db:
            row = self._policy(db)
            feedback = db.execute(
                "SELECT COUNT(*) AS total FROM learning_decisions WHERE reward IS NOT NULL"
            ).fetchone()
            pending = db.execute(
                "SELECT COUNT(*) AS total FROM learning_decisions WHERE reward IS NULL"
            ).fetchone()
        return {
            "algorithm":"LinUCB","autonomy":"controlled","status":row["status"],
            "version":int(row["version"]),"observations":int(row["observations"]),
            "feedback_count":int(feedback["total"]),"pending_feedback":int(pending["total"]),
            "alpha":float(row["alpha"]),"trained_at":row["trained_at"],
            "updated_at": row["updated_at"],
            "minimum_observations_to_publish": MIN_PUBLISH_OBSERVATIONS,
            "active":row["status"]=="active",
        }
