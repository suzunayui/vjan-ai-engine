//! The neural network, run by ONNX Runtime. This replaces PyTorch and `MortalEngine` in
//! Mortal's `engine.py`: observations and legal-action masks go in, masked Q values come out.

use std::path::Path;

use anyhow::{Context, Result, anyhow, ensure};
use ort::environment::Environment;
use ort::session::Session;
use ort::value::Tensor;
use riichi::consts::{ACTION_SPACE, obs_shape};

/// Mortal network version; both published models are version 4.
pub const VERSION: u32 = 4;

/// One loaded model.
pub struct Model {
    session: Session,
}

/// The Q values of every action for one observation; illegal actions are negative infinity.
pub type QValues = [f32; ACTION_SPACE];

impl Model {
    pub fn load(environment: &Environment, path: &Path, threads: usize) -> Result<Self> {
        let session = Session::builder(environment)
            .and_then(|builder| builder.with_intra_threads(threads).map_err(Into::into))
            .and_then(|mut builder| builder.commit_from_file(path))
            .map_err(|error| anyhow!("{error}"))
            .with_context(|| format!("failed to load {}", path.display()))?;
        Ok(Model { session })
    }

    /// Evaluates a batch. `observations` holds the feature planes of each position one after
    /// another, and `masks` their legal actions.
    pub fn evaluate(&mut self, observations: Vec<f32>, masks: Vec<bool>) -> Result<Vec<QValues>> {
        let (channels, width) = obs_shape(VERSION);
        let batch = masks.len() / ACTION_SPACE;
        ensure!(batch > 0 && masks.len() == batch * ACTION_SPACE, "invalid mask batch");
        ensure!(observations.len() == batch * channels * width, "invalid observation batch");
        let observations = Tensor::from_array(([batch, channels, width], observations)).map_err(|e| anyhow!("{e}"))?;
        let masks = Tensor::from_array(([batch, ACTION_SPACE], masks)).map_err(|e| anyhow!("{e}"))?;
        let outputs = self
            .session
            .run(ort::inputs!["obs" => observations, "mask" => masks])
            .map_err(|error| anyhow!("inference failed: {error}"))?;
        let (_, values) = outputs["q"].try_extract_tensor::<f32>().map_err(|e| anyhow!("{e}"))?;
        ensure!(values.len() == batch * ACTION_SPACE, "unexpected output size");
        Ok(values.chunks_exact(ACTION_SPACE).map(|row| row.try_into().expect("a full row")).collect())
    }
}

/// The action PyTorch's `argmax` picks: the first of the largest values.
pub fn best_action(values: &QValues) -> usize {
    let mut best = 0;
    for (action, &value) in values.iter().enumerate() {
        if value > values[best] {
            best = action;
        }
    }
    best
}
