//! An mjai bot for one seat. This is Mortal's `mjai::Bot` and `agent::MortalBatchAgent`
//! (libriichi, AGPL-3.0-or-later) with the call into Python replaced by [`Model`]; the way
//! an action index becomes an mjai event is carried over unchanged.

use anyhow::{Context, Result, ensure};
use riichi::consts::ACTION_SPACE;
use riichi::mjai::{Event, EventExt, EventWithCanAct, Metadata};
use riichi::state::PlayerState;
use riichi::tile::Tile;
use riichi::tu8;

use crate::model::{Model, QValues, VERSION, best_action};

pub struct Bot {
    seat: u8,
    state: PlayerState,
    /// Refuse a win the rules-based check says is not one, and take the next best action.
    agari_guard: bool,
}

/// What the network said about one position.
struct Evaluation {
    action: usize,
    q_values: QValues,
    mask: [bool; ACTION_SPACE],
}

impl Evaluation {
    fn meta(&self, state: &PlayerState) -> Metadata {
        let mut mask_bits = 0u64;
        let mut compact = Vec::new();
        for (action, (&value, &legal)) in self.q_values.iter().zip(&self.mask).enumerate() {
            if legal {
                mask_bits |= 1 << action;
                compact.push(value);
            }
        }
        Metadata {
            q_values: Some(compact),
            mask_bits: Some(mask_bits),
            is_greedy: Some(true),
            shanten: Some(state.shanten()),
            at_furiten: Some(state.at_furiten()),
            ..Default::default()
        }
    }
}

fn tile(action: usize) -> Result<Tile> {
    Tile::try_from(action).map_err(|_| anyhow::anyhow!("action {action} is not a tile"))
}

impl Bot {
    pub fn new(seat: u8, agari_guard: bool) -> Self {
        Bot { seat, state: PlayerState::new(seat), agari_guard }
    }

    /// Feeds one mjai event. Returns the bot's reaction when `can_act` and there is
    /// something for it to decide, `None` otherwise.
    pub fn react(&mut self, line: &str, can_act: bool, model: &mut Model) -> Result<Option<EventExt>> {
        let data: EventWithCanAct = serde_json::from_str(line).with_context(|| format!("failed to parse event {line}"))?;
        let cans = self.state.update(&data.event)?;
        if !can_act || matches!(data.can_act, Some(false)) || !cans.can_act() {
            return Ok(None);
        }
        self.reaction(model).context("failed to get reaction").map(Some)
    }

    /// Runs the network on the current position, and on the kan choice when there is one.
    fn evaluate(&self, model: &mut Model) -> Result<(Evaluation, Option<Evaluation>)> {
        let cans = self.state.last_cans();
        let need_kan_select = cans.can_ankan || cans.can_kakan;
        let mut observations = Vec::new();
        let mut masks = Vec::new();
        let mut rows = Vec::new();
        // The kan choice goes first in the batch, as in the original.
        for at_kan_select in [true, false] {
            if at_kan_select && !need_kan_select {
                continue;
            }
            let (features, mask) = self.state.encode_obs(VERSION, at_kan_select);
            observations.extend(features.iter().copied());
            let mask: [bool; ACTION_SPACE] = mask.as_slice().context("mask layout")?.try_into()?;
            masks.extend_from_slice(&mask);
            rows.push(mask);
        }
        let mut evaluations: Vec<Evaluation> = model
            .evaluate(observations, masks)?
            .into_iter()
            .zip(rows)
            .map(|(q_values, mask)| Evaluation { action: best_action(&q_values), q_values, mask })
            .collect();
        let main = evaluations.pop().context("no evaluation")?;
        Ok((main, evaluations.pop()))
    }

    fn reaction(&self, model: &mut Model) -> Result<EventExt> {
        let state = &self.state;
        let (evaluation, kan_select) = self.evaluate(model)?;
        let actor = self.seat;
        let akas_in_hand = state.akas_in_hand();
        let cans = state.last_cans();

        let action = if self.agari_guard && evaluation.action == 43 && !state.rule_based_agari() {
            // The engine wants agari, but the rule-based engine is against it: take the best
            // alternative instead.
            let mut q_values = evaluation.q_values;
            q_values[43] = f32::MIN;
            q_values.iter().enumerate().max_by(|(_, l), (_, r)| l.total_cmp(r)).map_or(45, |(index, _)| index)
        } else {
            evaluation.action
        };

        let last_kawa = || state.last_kawa_tile().context("invalid state: no last kawa tile");
        let event = match action {
            0..=36 => {
                ensure!(cans.can_discard, "failed discard check: {}", state.brief_info());
                let pai = tile(action)?;
                let tsumogiri = state.last_self_tsumo().is_some_and(|t| t == pai);
                Event::Dahai { actor, pai, tsumogiri }
            }
            37 => {
                ensure!(cans.can_riichi, "failed riichi check: {}", state.brief_info());
                Event::Reach { actor }
            }
            38 => {
                ensure!(cans.can_chi_low, "failed chi low check: {}", state.brief_info());
                let pai = last_kawa()?;
                let first = pai.next();
                let can_akaize_consumed = match pai.as_u8() {
                    tu8!(3m) | tu8!(4m) => akas_in_hand[0],
                    tu8!(3p) | tu8!(4p) => akas_in_hand[1],
                    tu8!(3s) | tu8!(4s) => akas_in_hand[2],
                    _ => false,
                };
                let consumed = if can_akaize_consumed { [first.akaize(), first.next().akaize()] } else { [first, first.next()] };
                Event::Chi { actor, target: cans.target_actor, pai, consumed }
            }
            39 => {
                ensure!(cans.can_chi_mid, "failed chi mid check: {}", state.brief_info());
                let pai = last_kawa()?;
                let can_akaize_consumed = match pai.as_u8() {
                    tu8!(4m) | tu8!(6m) => akas_in_hand[0],
                    tu8!(4p) | tu8!(6p) => akas_in_hand[1],
                    tu8!(4s) | tu8!(6s) => akas_in_hand[2],
                    _ => false,
                };
                let consumed = if can_akaize_consumed { [pai.prev().akaize(), pai.next().akaize()] } else { [pai.prev(), pai.next()] };
                Event::Chi { actor, target: cans.target_actor, pai, consumed }
            }
            40 => {
                ensure!(cans.can_chi_high, "failed chi high check: {}", state.brief_info());
                let pai = last_kawa()?;
                let last = pai.prev();
                let can_akaize_consumed = match pai.as_u8() {
                    tu8!(6m) | tu8!(7m) => akas_in_hand[0],
                    tu8!(6p) | tu8!(7p) => akas_in_hand[1],
                    tu8!(6s) | tu8!(7s) => akas_in_hand[2],
                    _ => false,
                };
                let consumed = if can_akaize_consumed { [last.prev().akaize(), last.akaize()] } else { [last.prev(), last] };
                Event::Chi { actor, target: cans.target_actor, pai, consumed }
            }
            41 => {
                ensure!(cans.can_pon, "failed pon check: {}", state.brief_info());
                let pai = last_kawa()?;
                let can_akaize_consumed = match pai.as_u8() {
                    tu8!(5m) => akas_in_hand[0],
                    tu8!(5p) => akas_in_hand[1],
                    tu8!(5s) => akas_in_hand[2],
                    _ => false,
                };
                let consumed = if can_akaize_consumed { [pai.akaize(), pai.deaka()] } else { [pai.deaka(); 2] };
                Event::Pon { actor, target: cans.target_actor, pai, consumed }
            }
            42 => {
                ensure!(cans.can_daiminkan || cans.can_ankan || cans.can_kakan, "failed kan check: {}", state.brief_info());
                let ankan_candidates = state.ankan_candidates();
                let kakan_candidates = state.kakan_candidates();
                let chosen = if let Some(kan) = &kan_select {
                    let chosen = tile(kan.action)?;
                    ensure!(
                        ankan_candidates.contains(&chosen) || kakan_candidates.contains(&chosen),
                        "kan choice not in kan candidates: {}",
                        state.brief_info()
                    );
                    chosen
                } else if cans.can_daiminkan {
                    last_kawa()?
                } else if cans.can_ankan {
                    ankan_candidates[0]
                } else {
                    kakan_candidates[0]
                };

                if cans.can_daiminkan {
                    let consumed = if chosen.is_aka() { [chosen.deaka(); 3] } else { [chosen.akaize(), chosen, chosen] };
                    Event::Daiminkan { actor, target: cans.target_actor, pai: chosen, consumed }
                } else if cans.can_ankan && ankan_candidates.contains(&chosen.deaka()) {
                    Event::Ankan { actor, consumed: [chosen.akaize(), chosen, chosen, chosen] }
                } else {
                    let can_akaize_target = match chosen.as_u8() {
                        tu8!(5m) => akas_in_hand[0],
                        tu8!(5p) => akas_in_hand[1],
                        tu8!(5s) => akas_in_hand[2],
                        _ => false,
                    };
                    let (pai, consumed) = if can_akaize_target {
                        (chosen.akaize(), [chosen.deaka(); 3])
                    } else {
                        (chosen.deaka(), [chosen.akaize(), chosen.deaka(), chosen.deaka()])
                    };
                    Event::Kakan { actor, pai, consumed }
                }
            }
            43 => {
                ensure!(cans.can_agari(), "failed hora check: {}", state.brief_info());
                Event::Hora { actor, target: cans.target_actor, deltas: None, ura_markers: None }
            }
            44 => {
                ensure!(cans.can_ryukyoku, "failed ryukyoku check: {}", state.brief_info());
                Event::Ryukyoku { deltas: None }
            }
            _ => Event::None,
        };

        let mut meta = evaluation.meta(state);
        meta.batch_size = Some(1 + usize::from(kan_select.is_some()));
        meta.kan_select = kan_select.map(|kan| Box::new(kan.meta(state)));
        Ok(EventExt { event, meta: Some(meta) })
    }
}
