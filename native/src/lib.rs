mod reports;
use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBool, PyBytes, PyList, PyString},
};
use rust_xlsxwriter::{Format, FormatAlign, Workbook, XlsxError};
use std::collections::{HashMap, HashSet};

type Totals = HashMap<String, f64>;
type Entry = (i32, i64, String, String, String, f64, Option<f64>, bool);
type Summary = (Totals, Totals, Totals, Totals, Totals);

fn add(map: &mut Totals, key: &str, value: f64) {
    *map.entry(key.to_owned()).or_default() += value;
}

#[pyfunction]
fn ledger(py: Python<'_>, mut rows: Vec<Entry>, start: i32, end: i32) -> Summary {
    py.detach(move || {
        rows.sort_by(|a, b| (a.0, a.1, &a.2).cmp(&(b.0, b.1, &b.2)));
        let (mut opening, mut incoming, mut outgoing, mut closing, mut delivered): Summary =
            Default::default();
        // Keep first-seen warehouse order for identical float summation.
        let mut indices = HashMap::new();
        let mut balances: Vec<(&str, Option<f64>, f64)> = Vec::new();
        for (day, _, _, code, warehouse, qty, after, sale) in &rows {
            if *day > end {
                break;
            }
            let idx = *indices.entry((code, warehouse)).or_insert_with(|| {
                balances.push((code, None, 0.));
                balances.len() - 1
            });
            let (_, before, balance) = &mut balances[idx];
            *balance = after.unwrap_or(*balance + qty);
            if *day < start {
                *before = Some(*balance);
                continue;
            }
            if *qty > 0. {
                add(&mut incoming, code, *qty)
            }
            if *qty < 0. {
                add(&mut outgoing, code, -qty)
            }
            if *sale {
                add(&mut delivered, code, -qty)
            }
        }
        for (item, before, balance) in balances {
            if let Some(q) = before {
                add(&mut opening, item, q)
            }
            add(&mut closing, item, balance);
        }
        (opening, incoming, outgoing, closing, delivered)
    })
}

type Plan = (Option<f64>, Vec<(i32, f64)>, f64, f64, f64, f64);
#[pyfunction]
fn replenish(
    plans: Vec<Plan>,
    start: i32,
    end: i32,
    horizon: i32,
    minimum: i32,
) -> PyResult<Vec<(i32, i32, Option<f64>, Option<i64>)>> {
    let mut results = Vec::new();
    for (opening, events, shipped, hand, reserved, due) in plans {
        let first = if opening.is_some() {
            start
        } else {
            events.first().map_or(end + 1, |e| e.0)
        };
        let mut day = first;
        let mut counted = start - 1;
        let mut balance = opening.unwrap_or_default();
        let mut days = 0;
        // Inclusive intervals. Several movements can share the same day.
        for (until, delta) in events.into_iter().chain([(end, 0.)]) {
            if until < day || until > end || day < start {
                if first == end + 1 && until == end {
                    break;
                }
                return Err(PyValueError::new_err("unsorted movement"));
            }
            if balance > 0.000001 {
                days += (until - day.max(counted + 1) + 1).max(0);
                counted = until;
            }
            day = until;
            balance += delta;
        }
        let rate = (days > 0).then(|| shipped.max(0.) / days as f64);
        let suggested = if days >= minimum {
            let q = (rate.unwrap_or_default() * horizon as f64 - hand + reserved - due - 0.000001)
                .ceil();
            if !q.is_finite() || q.abs() >= 9e15 {
                return Err(PyValueError::new_err("quantity"));
            }
            Some(q.max(0.) as i64)
        } else {
            None
        };
        results.push((days, end - first + 1 - days, rate, suggested));
    }
    Ok(results)
}

// Inspect without mutating Python slots. The caller commits a single prefix deletion.
#[pyfunction]
fn fifo_prefix(
    queue: &Bound<'_, PyList>,
    mut qty: f64,
    mut value: f64,
) -> PyResult<(usize, f64, f64)> {
    let mut count = 0;
    for row in queue.iter() {
        if qty == 0. {
            break;
        }
        let q = row.get_item(0)?.extract::<f64>()?;
        if !(q > 0. && q <= qty) {
            break;
        }
        qty -= q;
        value -= row.get_item(2)?.extract::<f64>()?;
        count += 1;
    }
    Ok((count, qty, value))
}

#[pyfunction]
fn ageing(slots: Vec<(i32, f64)>, limits: Vec<f64>) -> (f64, Vec<usize>) {
    let (mut weighted, mut total) = (0., 0.);
    let mut buckets = Vec::with_capacity(slots.len());
    for (days, qty) in slots {
        weighted += days as f64 * qty;
        total += qty;
        buckets.push(
            2 * limits
                .iter()
                .position(|limit| days as f64 <= *limit)
                .unwrap_or(limits.len()),
        );
    }
    (if total == 0. { 0. } else { weighted / total }, buckets)
}

fn xerr(e: XlsxError) -> PyErr {
    PyValueError::new_err(e.to_string())
}

#[pyfunction]
fn xlsx<'py>(
    py: Python<'py>,
    rows: &Bound<'py, PyList>,
    name: &str,
    quantities: HashSet<usize>,
    wrap: HashSet<usize>,
) -> PyResult<Bound<'py, PyBytes>> {
    let mut book = Workbook::new();
    let sheet = book.add_worksheet();
    sheet.set_name(name).map_err(xerr)?;
    let plain = Format::new().set_align(FormatAlign::VerticalCenter);
    let header = plain.clone().set_bold();
    let number = plain.clone().set_num_format("0");
    let wrapped = plain.clone().set_text_wrap();
    let mut widths: Vec<usize> = Vec::new();
    for (i, row) in rows.iter().enumerate() {
        let row = row.cast::<PyList>()?;
        widths.resize(widths.len().max(row.len()), 10);
        for (j, cell) in row.iter().enumerate() {
            if j >= 16384 || i >= 1048576 {
                return Err(PyValueError::new_err("Excel dimensions"));
            }
            let fmt = if i == 0 {
                &header
            } else if wrap.contains(&j) {
                &wrapped
            } else if quantities.contains(&j) {
                &number
            } else {
                &plain
            };
            let r = i as u32;
            let c = j as u16;
            let text = cell.str()?;
            let s = text.to_str()?;
            let length = s
                .split(['\n', '\r'])
                .map(|line| {
                    line.chars()
                        .map(|ch| if ch >= '\u{2e80}' { 2 } else { 1 })
                        .sum::<usize>()
                })
                .max()
                .unwrap_or(0);
            widths[j] = widths[j]
                .max(length + 2)
                .min(if wrap.contains(&j) { 42 } else { 80 });
            if cell.is_instance_of::<PyString>() {
                // Leave HTML, URLs and uncommon control codes to Frappe's own writer.
                if (s.contains('<') && s.contains('>'))
                    || s.contains("://")
                    || s.starts_with("mailto:")
                    || s.chars().any(|ch| ch < ' ' && !matches!(ch, '\n' | '\t'))
                {
                    return Err(PyValueError::new_err("Frappe text processing"));
                }
                if s.is_empty() {
                    sheet.write_blank(r, c, fmt).map_err(xerr)?;
                } else {
                    sheet.write_string_with_format(r, c, s, fmt).map_err(xerr)?;
                }
            } else if cell.is_instance_of::<PyBool>() {
                sheet
                    .write_boolean_with_format(r, c, cell.extract()?, fmt)
                    .map_err(xerr)?;
            } else {
                let v = cell.extract::<f64>()?;
                if !v.is_finite() {
                    return Err(PyValueError::new_err("invalid number"));
                }
                sheet.write_number_with_format(r, c, v, fmt).map_err(xerr)?;
            }
        }
    }
    for (j, width) in widths.into_iter().enumerate() {
        sheet
            .set_column_width(j as u16, width as f64)
            .map_err(xerr)?;
    }
    let bytes = py.detach(move || book.save_to_buffer()).map_err(xerr)?;
    Ok(PyBytes::new(py, &bytes))
}

#[pymodule]
fn solua_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("API_VERSION", 1)?;
    m.add_function(wrap_pyfunction!(reports::periods, m)?)?;
    m.add_function(wrap_pyfunction!(reports::balances, m)?)?;
    m.add_function(wrap_pyfunction!(ledger, m)?)?;
    m.add_function(wrap_pyfunction!(replenish, m)?)?;
    m.add_function(wrap_pyfunction!(fifo_prefix, m)?)?;
    m.add_function(wrap_pyfunction!(ageing, m)?)?;
    m.add_function(wrap_pyfunction!(xlsx, m)?)?;
    Ok(())
}
