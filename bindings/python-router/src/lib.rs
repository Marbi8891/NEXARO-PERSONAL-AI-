use std::collections::HashMap;

use nexaro_router::{Task, classify_task as rust_classify_task, select_model as rust_select_model};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

fn parse_task(value: Option<&str>) -> PyResult<Option<Task>> {
    match value {
        None => Ok(None),
        Some("coding") => Ok(Some(Task::Coding)),
        Some("writing") => Ok(Some(Task::Writing)),
        Some("reasoning") => Ok(Some(Task::Reasoning)),
        Some("general") => Ok(Some(Task::General)),
        Some(other) => Err(PyValueError::new_err(format!(
            "Unsupported router task: {other}"
        ))),
    }
}

#[pyfunction]
fn classify_task(message: &str) -> String {
    rust_classify_task(message).as_str().to_owned()
}

#[pyfunction]
#[pyo3(signature = (message, installed, overrides=None, task=None))]
fn select_model_native(
    message: &str,
    installed: Vec<String>,
    overrides: Option<HashMap<String, String>>,
    task: Option<&str>,
) -> PyResult<(String, Option<String>, String, bool)> {
    let task_override = parse_task(task)?;
    let routing = rust_select_model(message, &installed, overrides.as_ref(), task_override);
    Ok((
        routing.task.as_str().to_owned(),
        routing.model.clone(),
        routing.reason.to_owned(),
        routing.fallback(),
    ))
}

#[pymodule]
fn nexaro_router_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(classify_task, module)?)?;
    module.add_function(wrap_pyfunction!(select_model_native, module)?)?;
    Ok(())
}
