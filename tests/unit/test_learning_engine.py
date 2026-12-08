from ai_gateway.learning import (
    FEATURES,
    LearningStore,
    LinUCB,
    context_vector,
    init_learning_schema,
)
from nexaro_api.bootstrap import all_migrations, migrate
from nexaro_core.database import Database


def make_store(tmp_path):
    database = Database(tmp_path / "learning.db")
    with database.connect() as db:
        init_learning_schema(db)
    return database, LearningStore(database)


def test_context_vector_is_bounded_and_task_specific():
    features = context_vector("coding", 0.8, True)
    assert len(features) == FEATURES
    assert features[1] == 1.0
    assert features[-2:] == [0.8, 1.0]


def test_linucb_updates_and_round_trips_policy():
    features = context_vector("coding", 0.9, False)
    model = LinUCB(alpha=0.2)
    model.update("qwen-coder", features, 1.0)
    model.update("llama", features, 0.0)
    restored = LinUCB.from_dict(model.to_dict())
    assert restored.score("qwen-coder", features) > restored.score("llama", features)
    assert restored.choose(["qwen-coder", "llama"], features) == "qwen-coder"


def test_feedback_is_owned_single_use_and_candidate_requires_admin_publish(tmp_path):
    _, store = make_store(tmp_path)
    decision = store.decide(
        user_id="u1", task="coding", confidence=0.9, mixed=False,
        candidates=["qwen-coder", "llama"], baseline_model="qwen-coder",
    )
    assert not decision.applied
    assert store.feedback(
        decision_id=decision.decision_id, user_id="u1", rating=5
    )
    assert not store.feedback(
        decision_id=decision.decision_id, user_id="u1", rating=4
    )
    assert not store.feedback(
        decision_id=decision.decision_id, user_id="u2", rating=5
    )
    trained = store.train()
    assert trained["observations"] == 1 and trained["status"] == "candidate"
    try:
        store.publish()
    except ValueError:
        pass
    else:
        raise AssertionError("No debe publicarse con menos de cinco ratings")


def test_publish_and_disable_control_policy(tmp_path):
    _, store = make_store(tmp_path)
    for index in range(5):
        decision = store.decide(
            user_id="u1", task="coding", confidence=0.7, mixed=False,
            candidates=["qwen-coder", "llama"], baseline_model="qwen-coder",
        )
        assert store.feedback(
            decision_id=decision.decision_id, user_id="u1",
            rating=5 if index < 4 else 1,
        )
    store.train()
    assert store.publish()["active"]
    decision = store.decide(
        user_id="u1", task="coding", confidence=0.7, mixed=False,
        candidates=["qwen-coder", "llama"], baseline_model="qwen-coder",
    )
    assert decision.applied
    assert store.disable()["active"] is False


def test_learning_engine_is_registered_in_versioned_migrations(tmp_path):
    database = Database(tmp_path / "migrated.db")
    assert [migration.version for migration in all_migrations()][-1] == 24
    migrate(database)
    with database.connect() as db:
        tables = {
            row["name"] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        version = db.execute(
            "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone()["version"]
    assert version == 24
    assert {"learning_decisions", "learning_policy"} <= tables
