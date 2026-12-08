//! Ranges and option lists of every GUI field.
//!
//! The GUI reads them through the `catalog` command and the model clamps with them.
//! `verified: false` marks values taken from screenshots or the ALLControl manual,
//! not measured on a unit. Check those before wiring the protocol.

use std::collections::BTreeMap;

use serde::Serialize;

use crate::model::{self, FilterType, PeqBand, PEQ_BANDS};

/// Numeric range of one GUI field.
#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
pub struct Range {
    pub min: f64,
    pub max: f64,
    /// One wheel notch or arrow-key press.
    pub step: f64,
    pub default: f64,
    pub unit: &'static str,
    /// Display precision, and the resolution values are rounded to.
    pub decimals: u8,
    pub verified: bool,
}

impl Range {
    /// Clamps `value` into the range and rounds it to `decimals`. If `value` is NaN, returns the default.
    pub fn clamp(&self, value: f64) -> f64 {
        if value.is_nan() {
            return self.default;
        }
        let scale = 10f64.powi(i32::from(self.decimals));
        (value.clamp(self.min, self.max) * scale).round() / scale
    }
}

#[allow(clippy::too_many_arguments)]
const fn r(min: f64, max: f64, step: f64, default: f64, unit: &'static str, decimals: u8, verified: bool) -> Range {
    Range { min, max, step, default, unit, decimals, verified }
}

/// Every numeric field, keyed `<block>.<field>`. Decimals follow the wire resolution where it is known.
pub const RANGES: &[(&str, Range)] = &[
    ("channel.gain_db", r(-48.0, 12.0, 0.1, 0.0, "dB", 2, true)),
    ("channel.delay_ms", r(0.0, 100.0, 0.01, 0.0, "ms", 2, false)),
    ("hpf.freq_hz", r(20.0, 20000.0, 1.0, 20.0, "Hz", 0, false)),
    ("lpf.freq_hz", r(20.0, 20000.0, 1.0, 20000.0, "Hz", 0, false)),
    ("peq.freq_hz", r(20.0, 20000.0, 1.0, 1000.0, "Hz", 0, false)),
    ("peq.q", r(0.1, 20.0, 0.1, 1.0, "", 1, false)),
    ("peq.gain_db", r(-18.0, 18.0, 0.1, 0.0, "dB", 2, false)),
    ("limiter.threshold_dbu", r(-20.0, 24.0, 0.1, 24.0, "dBu", 2, false)),
    ("limiter.attack_ms", r(0.0, 100.0, 1.0, 0.0, "ms", 0, false)),
    ("limiter.release_ms", r(1.0, 1000.0, 1.0, 10.0, "ms", 0, false)),
    ("comp.freq_hz", r(20.0, 20000.0, 1.0, 1000.0, "Hz", 0, false)),
    ("comp.q", r(0.1, 20.0, 0.1, 1.0, "", 1, false)),
    ("comp.threshold_dbu", r(-48.0, 24.0, 0.1, 24.0, "dBu", 2, false)),
    ("comp.attack_ms", r(1.0, 200.0, 1.0, 50.0, "ms", 0, false)),
    ("comp.release_ms", r(1.0, 2000.0, 1.0, 50.0, "ms", 0, false)),
    ("comp.ratio", r(1.0, 20.0, 0.1, 5.0, ":1", 1, false)),
    ("send.gain_db", r(-48.0, 0.0, 0.1, 0.0, "dB", 2, false)),
    ("settings.auto_standby_min", r(0.0, 120.0, 5.0, 0.0, "min", 0, false)),
];

/// Returns the range named `key`. Panics on an unknown key: keys are internal and covered by tests.
pub fn range(key: &str) -> Range {
    RANGES
        .iter()
        .find(|(k, _)| *k == key)
        .map(|(_, r)| *r)
        .unwrap_or_else(|| panic!("unknown range key {key}"))
}

/// HPF/LPF family and slope. Only "Butterworth" (slope not shown) and "Linkwitz-Riley 24 dB" were seen.
pub const PASS_KINDS: &[&str] = &[
    "Butterworth 6 dB",
    "Butterworth 12 dB",
    "Butterworth 18 dB",
    "Butterworth 24 dB",
    "Linkwitz-Riley 12 dB",
    "Linkwitz-Riley 24 dB",
    "Linkwitz-Riley 48 dB",
    "Bessel 12 dB",
    "Bessel 24 dB",
];
/// Band filter of the four-band compressor. "Full Range" was seen; the others come from a related manual.
pub const COMP_FILTERS: &[&str] = &["Full Range", "Low Cut", "High Cut", "Band Cut"];
/// Input source. The main page shows AES and Dante selectors; the list per model is unknown.
pub const INPUT_SOURCES: &[&str] = &["Analog", "AES A", "AES B", "Dante 1", "Dante 2"];
pub const NETWORK_MODES: &[&str] = &["Auto (APIPA)", "DHCP", "Static"];
pub const ACCESS_LEVELS: &[&str] = &["Full control", "Read only"];
/// FIR length. Unknown: the AD442 screenshot shows "18" next to the FIR controls, which may not be a tap count.
pub const FIR_TAPS: &[u32] = &[256, 512, 1024];
/// Preset memories per unit. Unknown; the GUI lists them as "1: …".
pub const PRESET_SLOTS: usize = 20;
/// Longest channel, unit or preset name kept.
pub const NAME_MAX: usize = 24;

/// Everything the GUI needs to build its controls.
#[derive(Debug, Serialize)]
pub struct Catalog {
    pub ranges: BTreeMap<&'static str, Range>,
    pub peq_types: Vec<&'static str>,
    /// PEQ of a new channel, and what "Reset PEQ" restores.
    pub peq_default: [PeqBand; PEQ_BANDS],
    pub pass_kinds: &'static [&'static str],
    pub comp_filters: &'static [&'static str],
    pub input_sources: &'static [&'static str],
    pub network_modes: &'static [&'static str],
    pub access_levels: &'static [&'static str],
    pub fir_taps: &'static [u32],
    pub preset_slots: usize,
    pub name_max: usize,
}

pub fn catalog() -> Catalog {
    Catalog {
        ranges: RANGES.iter().copied().collect(),
        peq_types: FilterType::ALL.iter().map(|t| t.label()).collect(),
        peq_default: model::default_peq(),
        pass_kinds: PASS_KINDS,
        comp_filters: COMP_FILTERS,
        input_sources: INPUT_SOURCES,
        network_modes: NETWORK_MODES,
        access_levels: ACCESS_LEVELS,
        fir_taps: FIR_TAPS,
        preset_slots: PRESET_SLOTS,
        name_max: NAME_MAX,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clamp_limits_and_rounds() {
        let gain = range("channel.gain_db");
        assert_eq!(gain.clamp(30.0), 12.0);
        assert_eq!(gain.clamp(-11.154), -11.15);
        assert_eq!(gain.clamp(f64::NAN), 0.0);
    }

    #[test]
    fn defaults_lie_inside_their_ranges() {
        for (key, r) in RANGES {
            assert!(r.min <= r.default && r.default <= r.max, "{key}");
            assert_eq!(r.clamp(r.default), r.default, "{key}");
        }
    }

    #[test]
    fn peq_type_labels_match_serde_names() {
        for t in FilterType::ALL {
            assert_eq!(serde_json::to_value(t).unwrap(), serde_json::Value::from(t.label()));
        }
    }
}
