//! Native Rust counterpart of `scripts/benchmark_rust_breaker.py`.
//!
//! Runs the same scenarios, configurations and assertions without Python or PyO3, so the
//! binding cost can be separated from the state machine cost. Prints one JSON run to stdout.
//!
//! ```text
//! cargo build --release -p nexaro-breaker --example breaker_bench
//! target/release/examples/breaker_bench --iterations 50000 --warmup 5000 --threads 1,2,4
//! ```

use std::hint::black_box;
use std::sync::{Arc, Barrier, Mutex};
use std::thread;
use std::time::Instant;

use nexaro_breaker::CircuitBreaker;
use serde_json::{Value, json};

/// Constant monotonic time, equivalent to the Python benchmark clock.
const NOW: f64 = 100.0;

fn percentile(sorted: &[u64], fraction: f64) -> u64 {
    let index = ((fraction * sorted.len() as f64).ceil() as usize).max(1) - 1;
    sorted[index]
}

fn summarize(mut latencies: Vec<u64>, operations_per_sample: u64, elapsed: f64) -> Value {
    latencies.sort_unstable();
    let samples = latencies.len() as u64;
    let mean = latencies.iter().sum::<u64>() as f64 / samples as f64;
    json!({
        "samples": samples,
        "operations_per_sample": operations_per_sample,
        "p50_ns": percentile(&latencies, 0.50),
        "p95_ns": percentile(&latencies, 0.95),
        "p99_ns": percentile(&latencies, 0.99),
        "mean_ns": mean.round(),
        "samples_per_second": (samples as f64 / elapsed * 100.0).round() / 100.0,
        "operations_per_second":
            ((samples * operations_per_sample) as f64 / elapsed * 100.0).round() / 100.0,
        "cpu_seconds": Value::Null,
        "rss_delta_bytes": Value::Null,
    })
}

/// One sequence of the scenario; mirrors `scenario()` in the Python script.
fn operation(name: &str, breaker: &mut CircuitBreaker) {
    match name {
        "closed_allow" => assert!(breaker.allow(black_box(NOW)), "closed breaker rejected"),
        "failure_success" => {
            breaker.failure(black_box(NOW));
            breaker.success();
            assert_eq!(
                breaker.failures(),
                0,
                "success did not reset the failure count"
            );
        }
        "open_reject" => {
            breaker.failure(black_box(NOW));
            assert!(
                !breaker.allow(black_box(NOW)),
                "open breaker admitted traffic"
            );
            breaker.success();
        }
        "half_open_probe" => {
            breaker.failure(black_box(NOW));
            assert!(
                breaker.allow(black_box(NOW)),
                "half-open breaker rejected its probe"
            );
            assert!(
                !breaker.allow(black_box(NOW)),
                "admitted more than one probe"
            );
            breaker.success();
        }
        "timer_overhead" => {}
        other => panic!("unknown scenario {other}"),
    }
}

const SCENARIOS: [(&str, u32, f64, u64); 5] = [
    ("timer_overhead", 1, 30.0, 0),
    ("closed_allow", 1, 30.0, 1),
    ("failure_success", 1, 30.0, 2),
    ("open_reject", 1, 30.0, 3),
    ("half_open_probe", 1, 0.0, 4),
];

fn sequential(iterations: usize, warmup: usize) -> Value {
    let mut results = serde_json::Map::new();
    for (name, threshold, cooldown, operations) in SCENARIOS {
        let mut breaker = CircuitBreaker::new(threshold, cooldown).expect("positive threshold");
        for _ in 0..warmup {
            operation(name, &mut breaker);
        }
        let mut latencies = vec![0u64; iterations];
        let wall = Instant::now();
        for slot in &mut latencies {
            let started = Instant::now();
            operation(name, black_box(&mut breaker));
            *slot = started.elapsed().as_nanos() as u64;
        }
        let elapsed = wall.elapsed().as_secs_f64();
        results.insert(name.to_owned(), summarize(latencies, operations, elapsed));
    }
    Value::Object(results)
}

/// Shared breaker behind a mutex: the synchronization model the PyO3 binding uses.
fn contention(iterations: usize, threads: usize) -> Value {
    let mut results = serde_json::Map::new();
    for name in ["contended_allow", "contended_failure"] {
        let breaker = Arc::new(Mutex::new(
            CircuitBreaker::new(u32::MAX, 30.0).expect("positive threshold"),
        ));
        let barrier = Arc::new(Barrier::new(threads));
        let per_thread = (iterations / threads).max(1);
        let wall = Instant::now();
        let handles: Vec<_> = (0..threads)
            .map(|_| {
                let (breaker, barrier) = (Arc::clone(&breaker), Arc::clone(&barrier));
                thread::spawn(move || {
                    let mut latencies = Vec::with_capacity(per_thread);
                    barrier.wait();
                    for _ in 0..per_thread {
                        let started = Instant::now();
                        let mut guard = breaker.lock().expect("breaker lock poisoned");
                        if name == "contended_allow" {
                            assert!(guard.allow(black_box(NOW)));
                        } else {
                            guard.failure(black_box(NOW));
                        }
                        drop(guard);
                        latencies.push(started.elapsed().as_nanos() as u64);
                    }
                    latencies
                })
            })
            .collect();
        let latencies: Vec<u64> = handles
            .into_iter()
            .flat_map(|handle| handle.join().expect("benchmark thread panicked"))
            .collect();
        let elapsed = wall.elapsed().as_secs_f64();
        if name == "contended_failure" {
            let failures = breaker.lock().expect("breaker lock poisoned").failures();
            assert_eq!(
                failures as usize,
                per_thread * threads,
                "lost failure updates"
            );
        }
        let mut summary = summarize(latencies, 1, elapsed);
        summary["threads"] = json!(threads);
        results.insert(format!("{name}_t{threads}"), summary);
    }
    Value::Object(results)
}

fn main() {
    let mut iterations = 50_000usize;
    let mut warmup = 5_000usize;
    let mut threads: Vec<usize> = Vec::new();
    let mut args = std::env::args().skip(1);
    while let Some(flag) = args.next() {
        let value = args
            .next()
            .unwrap_or_else(|| panic!("missing value for {flag}"));
        match flag.as_str() {
            "--iterations" => iterations = value.parse().expect("--iterations must be > 0"),
            "--warmup" => warmup = value.parse().expect("--warmup must be >= 0"),
            "--threads" => {
                threads = value
                    .split(',')
                    .map(|item| item.trim().parse().expect("--threads must be positive"))
                    .collect();
            }
            other => panic!("unknown argument {other}"),
        }
    }
    assert!(iterations > 0, "--iterations must be > 0");
    assert!(
        threads.iter().all(|&count| count > 0),
        "--threads must be > 0"
    );

    let mut contended = serde_json::Map::new();
    for count in threads {
        if let Value::Object(entries) = contention(iterations, count) {
            contended.extend(entries);
        }
    }
    let report = json!({
        "scenarios": sequential(iterations, warmup),
        "contention": Value::Object(contended),
    });
    println!("{report}");
}
