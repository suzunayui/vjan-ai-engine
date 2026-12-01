//! The requests the game server makes: `status`, `decide` and `analyze`. This is the
//! stateless part of the Python service's `dispatch`, with the same checks and replies.

use std::collections::BTreeMap;
use std::path::Path;

use anyhow::{Context, Result, anyhow, bail, ensure};
use ort::environment::Environment;
use serde_json::{Value, json};

use crate::bot::Bot;
use crate::model::Model;

/// The published models, in the order the Python service lists them.
pub const MODELS: [&str; 2] = ["298k", "582500"];

pub struct Service {
    models: BTreeMap<String, Model>,
}

/// A request the caller got wrong, as opposed to a failure inside the engine.
#[derive(Debug)]
pub struct BadRequest(pub String);

impl std::fmt::Display for BadRequest {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for BadRequest {}

fn bad<T>(message: &str) -> Result<T> {
    Err(BadRequest(message.to_string()).into())
}

/// Names of the tiles for the first 37 actions, as the Python service spells them.
fn tile_name(action: usize) -> String {
    match action {
        0..=26 => format!("{}{}", action % 9 + 1, ["m", "p", "s"][action / 9]),
        27..=33 => ["E", "S", "W", "N", "P", "F", "C"][action - 27].to_string(),
        _ => ["5mr", "5pr", "5sr"][action - 34].to_string(),
    }
}

impl Service {
    /// Loads every model from `directory` (`mortal_<name>.onnx`), each with its own session.
    pub fn load(directory: &Path, threads: usize) -> Result<Self> {
        let environment: Environment = ort::init().with_name("mortal").build().map_err(|e| anyhow!("{e}"))?;
        let mut models = BTreeMap::new();
        for name in MODELS {
            let path = directory.join(format!("mortal_{name}.onnx"));
            models.insert(name.to_string(), Model::load(&environment, &path, threads)?);
        }
        Ok(Service { models })
    }

    pub fn status(&self) -> Value {
        json!({ "device": "cpu", "models": MODELS, "loaded_models": self.models.keys().collect::<Vec<_>>(), "sessions": 0 })
    }

    /// Replays the current hand for `seat` and returns the bot's reaction to its last event.
    /// A riichi declaration is followed through to its discard, as one decision.
    fn react(&mut self, data: &Value) -> Result<(String, String, Value)> {
        let seat = match data["seat"].as_i64() {
            Some(seat @ 0..=3) if data["seat"].is_i64() || data["seat"].is_u64() => seat as u8,
            _ => return bad("seat must be 0..3"),
        };
        let Some(events) = data["events"].as_array().filter(|e| (3..=512).contains(&e.len()) && e.iter().all(Value::is_object))
        else {
            return bad("expected current-hand mjai history (3..512 events)");
        };
        if events[0]["type"] != "start_game" || events[1]["type"] != "start_kyoku" {
            return bad("history must begin with start_game and start_kyoku");
        }
        let boundary = |event: &Value| matches!(event["type"].as_str(), Some("start_game" | "start_kyoku" | "end_game" | "end_kyoku"));
        if events[2..].iter().any(boundary) {
            return bad("provide a single current hand");
        }
        let name = data["model"].as_str().unwrap_or("");
        let Some(model) = self.models.get_mut(name) else {
            return bad("unknown model");
        };

        let mut bot = Bot::new(seat, true);
        let mut reaction = None;
        for (index, event) in events.iter().enumerate() {
            let mut event = event.clone();
            event["can_act"] = json!(index == events.len() - 1);
            reaction = bot.react(&event.to_string(), true, model).map_err(|e| BadRequest(format!("{e:#}")))?;
        }
        let mut result = match reaction {
            Some(reaction) => serde_json::to_value(reaction)?,
            None => json!({ "type": "none" }),
        };
        let preferred = result["type"].as_str().unwrap_or("none").to_string();
        if preferred == "reach" {
            let declared = json!({ "type": "reach", "actor": seat }).to_string();
            result = match bot.react(&declared, true, model).map_err(|e| BadRequest(format!("{e:#}")))? {
                Some(reaction) => serde_json::to_value(reaction)?,
                None => json!({ "type": "none" }),
            };
        }
        Ok((name.to_string(), preferred, result))
    }

    /// The move to make: `{"model", "riichi", "action"}`.
    pub fn decide(&mut self, data: &Value) -> Result<Value> {
        let (model, preferred, mut result) = self.react(data)?;
        result.as_object_mut().context("an event object")?.remove("meta");
        Ok(json!({ "model": model, "riichi": preferred == "reach", "action": result }))
    }

    /// The discards the network considered, best first: `{"model", "preferred_action", "candidates"}`.
    pub fn analyze(&mut self, data: &Value) -> Result<Value> {
        let (model, preferred, result) = self.react(data)?;
        let mask = result["meta"]["mask_bits"].as_u64().unwrap_or(0);
        let mut values = result["meta"]["q_values"].as_array().into_iter().flatten();
        let mut candidates = Vec::new();
        for action in 0..46 {
            if mask & (1 << action) != 0 {
                let value = values.next().context("fewer q values than legal actions")?;
                if action < 37 {
                    candidates.push((tile_name(action), value.as_f64().unwrap_or(f64::NEG_INFINITY)));
                }
            }
        }
        // Stable, like Python's sort: equal values keep their action order.
        candidates.sort_by(|left, right| right.1.total_cmp(&left.1));
        let candidates: Vec<Value> = candidates.into_iter().map(|(pai, value)| json!({ "pai": pai, "value": value })).collect();
        Ok(json!({ "model": model, "preferred_action": preferred, "candidates": candidates }))
    }

    /// The raw reaction with its metadata, for comparing implementations.
    pub fn raw(&mut self, data: &Value) -> Result<Value> {
        Ok(self.react(data)?.2)
    }

    pub fn dispatch(&mut self, method: &str, path: &str, data: &Value) -> Result<Value> {
        match (method, path) {
            ("GET", "/v1/status") => Ok(self.status()),
            ("POST", "/v1/decide") => self.decide(data),
            ("POST", "/v1/analyze") => self.analyze(data),
            _ => bail!(NotFound),
        }
    }
}

#[derive(Debug)]
pub struct NotFound;

impl std::fmt::Display for NotFound {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("unknown endpoint")
    }
}

impl std::error::Error for NotFound {}

/// Checks a request body is a JSON object, as the Python service requires.
pub fn parse_body(body: &[u8]) -> Result<Value> {
    if body.is_empty() {
        return Ok(json!({}));
    }
    let value: Value = serde_json::from_slice(body).map_err(|e| BadRequest(e.to_string()))?;
    ensure!(value.is_object(), BadRequest("JSON object required".to_string()));
    Ok(value)
}
