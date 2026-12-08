//! Fake meter readings. Inputs carry a wobbling programme signal; outputs mix them through
//! their sends, gain and dynamics. Mute and standby give silence. Nothing here models the
//! real DSP: it only makes the GUI's mock units react to their settings.

use serde::Serialize;

use crate::model::{Channel, Device};

/// Level reported for silence. JSON cannot carry −∞.
pub const SILENCE_DBU: f64 = -120.0;

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
pub struct Level {
    pub level_dbu: f64,
    /// Gain reduction from the compressor and limiter together.
    pub gr_db: f64,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Meters {
    pub inputs: Vec<Level>,
    pub outputs: Vec<Level>,
}

/// Returns the meter readings of `device` at time `t` seconds. Same `t`, same readings.
pub fn meters(device: &Device, t: f64) -> Meters {
    let p = &device.program;
    let standby = device.settings.standby;
    let inputs: Vec<Level> = p
        .inputs
        .iter()
        .enumerate()
        .map(|(i, ch)| {
            let signal = -18.0 + 6.0 * (t * 0.9 + i as f64 * 1.7).sin() + 3.0 * noise(t, i as u64);
            dynamics(if standby || ch.mute { SILENCE_DBU } else { signal + ch.gain_db }, ch)
        })
        .collect();
    let outputs = p
        .outputs
        .iter()
        .map(|ch| {
            let power: f64 = ch
                .sends
                .iter()
                .flatten()
                .zip(&inputs)
                .filter(|(send, level)| !send.mute && level.level_dbu > SILENCE_DBU)
                .map(|(send, level)| 10f64.powf((level.level_dbu + send.gain_db) / 10.0))
                .sum();
            let silent = standby || ch.mute || power <= 0.0;
            dynamics(if silent { SILENCE_DBU } else { 10.0 * power.log10() + ch.gain_db }, ch)
        })
        .collect();
    Meters { inputs, outputs }
}

/// Applies the compressor bands, then the limiter, to `level_dbu` with hard knees.
fn dynamics(level_dbu: f64, ch: &Channel) -> Level {
    if level_dbu <= SILENCE_DBU {
        return Level { level_dbu: SILENCE_DBU, gr_db: 0.0 };
    }
    let comp = ch
        .compressor
        .bands
        .iter()
        .filter(|b| b.enabled)
        .map(|b| (level_dbu - b.threshold_dbu).max(0.0) * (1.0 - 1.0 / b.ratio))
        .fold(0.0, f64::max);
    let compressed = level_dbu - comp;
    let limit = (compressed - ch.limiter.threshold_dbu).max(0.0);
    Level { level_dbu: (compressed - limit).max(SILENCE_DBU), gr_db: comp + limit }
}

/// Returns a value in [−1, 1] that changes 25 times per second and differs per `channel`.
fn noise(t: f64, channel: u64) -> f64 {
    let mut x = ((t * 25.0) as u64) ^ channel.wrapping_mul(0x9E37_79B9_7F4A_7C15);
    x = (x ^ (x >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    x ^= x >> 31;
    x as f64 / u64::MAX as f64 * 2.0 - 1.0
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Device, Info, Model};

    fn device() -> Device {
        Device::new(Info {
            model: Model::AD42,
            mac: "00:00:00:00:00:00".into(),
            ip: "169.254.0.1".into(),
            firmware: "test".into(),
            online: true,
            synced: true,
        })
    }

    #[test]
    fn mute_and_standby_are_silent() {
        let mut d = device();
        d.program.inputs[1].mute = true;
        d.program.outputs[2].mute = true;
        let m = meters(&d, 1.0);
        assert_eq!(m.inputs[1].level_dbu, SILENCE_DBU);
        assert_eq!(m.outputs[1].level_dbu, SILENCE_DBU, "routes only the muted input");
        assert_eq!(m.outputs[2].level_dbu, SILENCE_DBU);
        assert!(m.outputs[0].level_dbu > SILENCE_DBU);
        d.settings.standby = true;
        assert!(meters(&d, 1.0).outputs.iter().all(|l| l.level_dbu == SILENCE_DBU));
    }

    #[test]
    fn limiter_caps_a_hot_signal() {
        let mut d = device();
        d.program.inputs[0].gain_db = 12.0;
        d.program.inputs[0].limiter.threshold_dbu = -20.0;
        let level = meters(&d, 2.0).inputs[0];
        assert!(level.gr_db > 0.0);
        assert!((level.level_dbu - -20.0).abs() < 1e-9);
    }
}
