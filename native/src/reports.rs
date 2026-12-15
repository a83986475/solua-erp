use pyo3::{exceptions::PyValueError, prelude::*};
use std::collections::HashMap;

// Preserve Python insertion order when adding warehouse balances.
type Snapshot = Vec<(String, f64)>;
type History = HashMap<String, Snapshot>;
type Movement = (String, String, String, f64, Option<f64>);

#[pyfunction]
pub fn periods(
    py: Python<'_>,
    expected: Vec<String>,
    rows: Vec<Movement>,
) -> HashMap<String, HashMap<String, Vec<f64>>> {
    py.detach(move || {
        let mut histories: HashMap<String, History> = HashMap::new();
        let mut balances: HashMap<String, Snapshot> = HashMap::new();
        for (code, warehouse, period, delta, reset) in rows {
            let history = histories.entry(code.clone()).or_default();
            let balance = balances.entry(code).or_default();
            if !history.contains_key(&period) {
                let mut previous: Option<&String> = None;
                for label in &expected {
                    if *label == period {
                        break;
                    }
                    if !history.contains_key(label) {
                        if let Some(key) = previous {
                            history.insert(label.clone(), history[key].clone());
                        }
                    }
                    previous = history.contains_key(label).then_some(label);
                }
                history.insert(period.clone(), balance.clone());
            }
            let index = balance
                .iter()
                .position(|(wh, _)| wh == &warehouse)
                .unwrap_or_else(|| {
                    balance.push((warehouse.clone(), 0.0));
                    balance.len() - 1
                });
            let current = &mut balance[index].1;
            *current += reset.map_or(delta, |value| value - *current);
            let snapshot = history.get_mut(&period).unwrap();
            if let Some(slot) = snapshot.iter_mut().find(|(wh, _)| wh == &warehouse) {
                slot.1 = *current;
            } else {
                snapshot.push((warehouse, *current));
            }
        }
        histories
            .into_iter()
            .map(|(code, periods)| {
                (
                    code,
                    periods
                        .into_iter()
                        .map(|(label, vals)| {
                            (label, vals.into_iter().map(|(_, v)| v).collect::<Vec<_>>())
                        })
                        .collect::<HashMap<_, _>>(),
                )
            })
            .collect()
    })
}

// opening qty/value, inbound qty/value, outbound qty/value, closing qty/value
type State = [f64; 8];
type Delta = (usize, bool, f64, f64, bool, bool);

#[pyfunction]
pub fn balances(py: Python<'_>, mut states: Vec<State>, rows: Vec<Delta>) -> PyResult<Vec<State>> {
    py.detach(move || {
        for (index, opening, qty, value, qty_positive, value_positive) in rows {
            let state = states
                .get_mut(index)
                .ok_or_else(|| PyValueError::new_err("balance index"))?;
            if opening {
                state[0] += qty;
                state[1] += value;
            } else {
                if qty_positive {
                    state[2] += qty;
                } else {
                    state[4] += qty.abs();
                }
                if value_positive {
                    state[3] += value;
                } else {
                    state[5] += value.abs();
                }
            }
            state[6] += qty;
            state[7] += value;
        }
        Ok(states)
    })
}
