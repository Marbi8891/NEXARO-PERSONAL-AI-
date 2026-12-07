"""Operaciones tipadas (APEX M3): el servidor decide el argv; nada de comandos libres."""

import pytest

from products.agent_runtime.operations import OperationError, build_argv


def test_python_run_builds_a_safe_argv() -> None:
    assert build_argv("python.run", {"path": "src/main.py", "args": ["--n", "3"]}) == [
        "python3",
        "./src/main.py",
        "--n",
        "3",
    ]


def test_leading_dash_file_is_not_an_interpreter_option() -> None:
    assert build_argv("python.run", {"path": "-c.py"})[1] == "./-c.py"


def test_unittest_takes_no_params() -> None:
    assert build_argv("python.unittest", {}) == ["python3", "-m", "unittest"]
    with pytest.raises(OperationError):
        build_argv("python.unittest", {"pattern": "*"})


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("shell", {"cmd": "ls"}),
        ("python.run", {}),
        ("python.run", {"path": "/etc/passwd.py"}),
        ("python.run", {"path": "../other/x.py"}),
        ("python.run", {"path": "a/../../x.py"}),
        ("python.run", {"path": "script.sh"}),
        ("python.run", {"path": "x.py", "cmd": "rm"}),
        ("python.run", {"path": 3}),
        ("python.run", {"path": "x.py", "args": "-c import os"}),
        ("python.run", {"path": "x.py", "args": ["a"] * 17}),
        ("python.run", {"path": "x.py", "args": ["a" * 257]}),
        ("python.run", {"path": "x.py", "args": ["a\x00b"]}),
    ],
)
def test_rejected(operation: str, params: dict) -> None:
    with pytest.raises(OperationError):
        build_argv(operation, params)
