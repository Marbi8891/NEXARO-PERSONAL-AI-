//! Clasifica una línea JSON (cadena) por línea de stdin y escribe el resultado en JSON.
//! Lo usa el fuzz diferencial (scripts/router_fuzz.py) para comparar con Python.
use std::io::{BufRead, Write};

fn main() {
    let stdin = std::io::stdin();
    let mut out = std::io::BufWriter::new(std::io::stdout());
    for line in stdin.lock().lines() {
        let message: String = serde_json::from_str(&line.expect("stdin")).expect("JSON string");
        let result = nexaro_router::classify(&message, None, None);
        serde_json::to_writer(&mut out, &result).expect("write");
        out.write_all(b"\n").expect("write");
    }
}
