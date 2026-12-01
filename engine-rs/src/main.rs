//! Mortal's inference service without Python.
//!
//! ```text
//! mortal-engine serve --models <dir> --token-file <file> [--port 17865] [--threads 1] [--max-inflight 2]
//! mortal-engine eval  --models <dir> --model 298k [--threads 1] < corpus.jsonl > results.jsonl
//! ```
//! `serve` answers the same requests as the Python service (`/v1/status`, `/v1/decide`,
//! `/v1/analyze`) on 127.0.0.1. `eval` reads `{"seat", "events"}` lines and writes what the
//! engine decides for each, with timings, to compare against the Python implementation.

mod bot;
mod model;
mod service;

use std::io::{BufRead, Read, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use tiny_http::{Header, Method, Response, Server};

use service::{BadRequest, NotFound, Service};

/// Value of a `--name value` option.
fn option(name: &str) -> Option<String> {
    let mut arguments = std::env::args().skip(2);
    while let Some(argument) = arguments.next() {
        if argument == name {
            return arguments.next();
        }
    }
    None
}

fn number(name: &str, default: usize) -> Result<usize> {
    match option(name) {
        Some(text) => text.parse().with_context(|| format!("{name} takes a number")),
        None => Ok(default),
    }
}

fn models() -> Result<PathBuf> {
    option("--models").map(PathBuf::from).context("--models <directory> is required")
}

fn eval() -> Result<()> {
    let threads = number("--threads", 1)?;
    let model = option("--model").context("--model is required")?;
    let started = Instant::now();
    let mut service = Service::load(&models()?, threads)?;
    eprintln!("loaded in {:.0} ms", started.elapsed().as_secs_f64() * 1000.0);
    let stdout = std::io::stdout();
    let mut out = std::io::BufWriter::new(stdout.lock());
    for line in std::io::stdin().lock().lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let mut request: Value = serde_json::from_str(&line)?;
        request["model"] = json!(model);
        let started = Instant::now();
        let decided = service.decide(&request);
        let decide_ms = started.elapsed().as_secs_f64() * 1000.0;
        let record = match decided {
            Ok(decide) => json!({
                "decide": decide, "decide_ms": decide_ms,
                "analyze": service.analyze(&request)?, "raw": service.raw(&request)?,
            }),
            Err(error) => json!({ "error": format!("{error:#}") }),
        };
        writeln!(out, "{record}")?;
    }
    Ok(())
}

/// Compares two strings without stopping at the first difference.
fn same(left: &str, right: &str) -> bool {
    left.len() == right.len() && left.bytes().zip(right.bytes()).fold(0, |acc, (a, b)| acc | (a ^ b)) == 0
}

struct Counters {
    inflight: AtomicUsize,
    max_inflight_observed: AtomicUsize,
    rejected: AtomicUsize,
    completed: AtomicUsize,
}

fn respond(request: tiny_http::Request, status: u16, body: &Value) {
    let headers = [("Content-Type", "application/json; charset=utf-8"), ("Cache-Control", "no-store")];
    let mut response = Response::from_string(body.to_string()).with_status_code(status);
    for (name, value) in headers {
        response.add_header(Header::from_bytes(name, value).expect("a valid header"));
    }
    // The client may already be gone; there is nothing useful to do about it.
    let _ = request.respond(response);
}

fn serve() -> Result<()> {
    let port = number("--port", 17865)?;
    let threads = number("--threads", 1)?;
    let limit = number("--max-inflight", 2)?;
    ensure!((1..=65535).contains(&port) && (1..=2).contains(&threads) && (1..=2).contains(&limit), "invalid port, thread count or limit");
    let token_file = option("--token-file").context("--token-file is required")?;
    let token = std::fs::read_to_string(&token_file).with_context(|| format!("cannot read {token_file}"))?.trim().to_string();
    ensure!(token.len() >= 32 && !token.chars().any(char::is_whitespace), "invalid token");
    let expected = format!("Bearer {token}");

    let service = Arc::new(Mutex::new(Service::load(&models()?, threads)?));
    let counters = Arc::new(Counters {
        inflight: AtomicUsize::new(0),
        max_inflight_observed: AtomicUsize::new(0),
        rejected: AtomicUsize::new(0),
        completed: AtomicUsize::new(0),
    });
    let server = Arc::new(Server::http(("127.0.0.1", port as u16)).map_err(|e| anyhow::anyhow!("{e}"))?);
    println!("MORTAL_LOCAL_READY bind=127.0.0.1:{port} threads={threads} limit={limit}");

    // A few more workers than the inference limit, so that excess requests are refused
    // promptly instead of queueing.
    let workers: Vec<_> = (0..limit + 2)
        .map(|_| {
            let (server, service, counters, expected) = (server.clone(), service.clone(), counters.clone(), expected.clone());
            std::thread::spawn(move || {
                for mut request in server.incoming_requests() {
                    let header = |name: &str| {
                        request.headers().iter().find(|h| h.field.as_str().as_str().eq_ignore_ascii_case(name)).map(|h| h.value.as_str().to_string())
                    };
                    if header("Origin").is_some_and(|origin| !origin.is_empty()) {
                        respond(request, 403, &json!({ "error": "browser origins are not allowed" }));
                        continue;
                    }
                    if !same(&header("Authorization").unwrap_or_default(), &expected) {
                        respond(request, 401, &json!({ "error": "invalid API token" }));
                        continue;
                    }
                    let method = match request.method() {
                        Method::Get => "GET",
                        Method::Post => "POST",
                        Method::Delete => "DELETE",
                        _ => "",
                    };
                    let inference = method != "GET";
                    if inference {
                        let now = counters.inflight.fetch_add(1, Ordering::SeqCst) + 1;
                        if now > limit {
                            counters.inflight.fetch_sub(1, Ordering::SeqCst);
                            counters.rejected.fetch_add(1, Ordering::SeqCst);
                            respond(request, 429, &json!({ "error": "inference limit reached", "limit": limit }));
                            continue;
                        }
                        counters.max_inflight_observed.fetch_max(now, Ordering::SeqCst);
                    }
                    let path = request.url().to_string();
                    let (status, body) = match handle(&mut request, method, &path, &service, &counters, limit) {
                        Ok(body) => (200, body),
                        Err(error) if error.is::<NotFound>() => (404, json!({ "error": error.to_string() })),
                        Err(error) if error.is::<BadRequest>() => (400, json!({ "error": error.to_string() })),
                        Err(error) if error.is::<TooLarge>() => (413, json!({ "error": "request too large" })),
                        Err(_) => (500, json!({ "error": "internal error; restart service if it persists" })),
                    };
                    if inference {
                        counters.inflight.fetch_sub(1, Ordering::SeqCst);
                        counters.completed.fetch_add(1, Ordering::SeqCst);
                    }
                    respond(request, status, &body);
                }
            })
        })
        .collect();
    for worker in workers {
        let _ = worker.join();
    }
    Ok(())
}

#[derive(Debug)]
struct TooLarge;

impl std::fmt::Display for TooLarge {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("request too large")
    }
}

impl std::error::Error for TooLarge {}

fn handle(
    request: &mut tiny_http::Request,
    method: &str,
    path: &str,
    service: &Mutex<Service>,
    counters: &Counters,
    limit: usize,
) -> Result<Value> {
    const MAX_BODY: usize = 1_048_576;
    if request.body_length().is_some_and(|length| length > MAX_BODY) {
        bail!(TooLarge);
    }
    let mut body = Vec::new();
    request.as_reader().take(MAX_BODY as u64 + 1).read_to_end(&mut body)?;
    if body.len() > MAX_BODY {
        bail!(TooLarge);
    }
    let data = service::parse_body(&body)?;
    let mut service = service.lock().map_err(|_| anyhow::anyhow!("the engine lock is poisoned"))?;
    let mut result = service.dispatch(method, path, &data)?;
    if method == "GET" && path == "/v1/status" {
        result["inflight"] = json!(counters.inflight.load(Ordering::SeqCst));
        result["max_inflight_observed"] = json!(counters.max_inflight_observed.load(Ordering::SeqCst));
        result["rejected"] = json!(counters.rejected.load(Ordering::SeqCst));
        result["completed"] = json!(counters.completed.load(Ordering::SeqCst));
        result["inference_limit"] = json!(limit);
    }
    Ok(result)
}

fn main() -> Result<()> {
    match std::env::args().nth(1).as_deref() {
        Some("serve") => serve(),
        Some("eval") => eval(),
        _ => bail!("usage: mortal-engine serve|eval --models <dir> ... (see the README)"),
    }
}
