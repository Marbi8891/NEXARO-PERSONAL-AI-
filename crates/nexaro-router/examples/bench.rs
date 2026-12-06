//! Benchmark del router en Rust: lee mensajes (JSON, una cadena por línea) de stdin y mide la
//! clasificación y la decisión completa con cinco candidatos. Salida: JSON con µs por llamada.
//! Lo lanza scripts/bench_router_topics.py, que mide lo mismo en Python con los mismos mensajes.
use nexaro_router::{Measured, ModelProfile, RouteOptions, classify, route};
use std::io::BufRead;
use std::time::Instant;

fn candidates() -> Vec<ModelProfile> {
    [
        ("qwen2.5:3b", 3.1),
        ("qwen2.5-coder:3b", 3.1),
        ("llama3.2:3b", 3.2),
        ("gemma3:4b", 4.3),
        ("deepseek-r1:14b", 14.8),
    ]
    .into_iter()
    .map(|(name, params)| {
        ModelProfile::declared(Measured {
            name: name.to_owned(),
            available: true,
            parameters_b: Some(params),
            ..Measured::default()
        })
    })
    .collect()
}

fn main() {
    let messages: Vec<String> = std::io::stdin()
        .lock()
        .lines()
        .map(|line| serde_json::from_str(&line.expect("stdin")).expect("JSON string"))
        .collect();
    let rounds: usize = std::env::args()
        .nth(1)
        .and_then(|n| n.parse().ok())
        .unwrap_or(20);
    let profiles = candidates();
    let options = RouteOptions {
        current: Some("qwen2.5:3b"),
        ..RouteOptions::default()
    };
    // Calentamiento: compila las expresiones y llena cachés.
    for message in &messages {
        std::hint::black_box(route(message, &profiles, &options));
    }
    let calls = (messages.len() * rounds) as f64;
    let started = Instant::now();
    for _ in 0..rounds {
        for message in &messages {
            std::hint::black_box(classify(message, None, None));
        }
    }
    let classify_us = started.elapsed().as_secs_f64() * 1e6 / calls;
    let started = Instant::now();
    for _ in 0..rounds {
        for message in &messages {
            std::hint::black_box(route(message, &profiles, &options));
        }
    }
    let route_us = started.elapsed().as_secs_f64() * 1e6 / calls;
    println!("{{\"classify_us\": {classify_us:.3}, \"route_us\": {route_us:.3}}}");
}
