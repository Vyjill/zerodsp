//! Device state as the GUI sees it: one field per control, no wire format.
//!
//! The GUI addresses fields with JSON pointers into [`Device`], e.g.
//! `/program/outputs/0/peq/2/gain_db`. Field names here are therefore part of the GUI contract.

use std::net::Ipv4Addr;

use serde::{Deserialize, Serialize};

use crate::catalog::{self, range};

pub const CHANNELS: usize = 4;
pub const PEQ_BANDS: usize = 10;
pub const COMP_BANDS: usize = 4;

/// Default PEQ frequencies: octaves from 20 Hz, as on the AD442 output page.
const PEQ_DEFAULT_HZ: [f64; PEQ_BANDS] = [20.0, 40.0, 80.0, 160.0, 320.0, 640.0, 1280.0, 2560.0, 5120.0, 10240.0];
const PASS_DEFAULT_KIND: &str = "Linkwitz-Riley 24 dB";
const FIR_DEFAULT_TAPS: u32 = 512;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Model {
    AD42,
    AD442,
}

impl Model {
    /// Returns true if outputs of this model have a FIR block. Seen on the AD442 only.
    pub fn has_fir(self) -> bool {
        self == Model::AD442
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Bus {
    Inputs,
    Outputs,
}

impl Bus {
    /// Returns the GUI label of channel `index` (zero-based) on this bus, e.g. "Out 2".
    pub fn label(self, index: usize) -> String {
        match self {
            Bus::Inputs => format!("In {}", index + 1),
            Bus::Outputs => format!("Out {}", index + 1),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ChannelRef {
    pub bus: Bus,
    pub index: usize,
}

impl ChannelRef {
    pub fn label(self) -> String {
        self.bus.label(self.index)
    }

    /// Returns the other channel of this channel's link pair (1↔2, 3↔4).
    pub fn partner(self) -> ChannelRef {
        ChannelRef { index: self.index ^ 1, ..self }
    }

    /// Returns an error if `index` is not a channel.
    pub fn check(self) -> Result<Self, String> {
        if self.index < CHANNELS {
            Ok(self)
        } else {
            Err(format!("no channel {} on {:?}", self.index + 1, self.bus))
        }
    }
}

/// PEQ filter type, with the labels of the GUI dropdown. All eight were captured.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum FilterType {
    Bell,
    Notch,
    AllPass,
    #[serde(rename = "Low Shelf")]
    LowShelf,
    #[serde(rename = "High Shelf")]
    HighShelf,
    #[serde(rename = "Band Pass")]
    BandPass,
    #[serde(rename = "High Pass")]
    HighPass,
    #[serde(rename = "Low Pass")]
    LowPass,
}

impl FilterType {
    pub const ALL: [FilterType; 8] = [
        FilterType::Bell,
        FilterType::Notch,
        FilterType::AllPass,
        FilterType::LowShelf,
        FilterType::HighShelf,
        FilterType::BandPass,
        FilterType::HighPass,
        FilterType::LowPass,
    ];

    pub fn label(self) -> &'static str {
        match self {
            FilterType::Bell => "Bell",
            FilterType::Notch => "Notch",
            FilterType::AllPass => "AllPass",
            FilterType::LowShelf => "Low Shelf",
            FilterType::HighShelf => "High Shelf",
            FilterType::BandPass => "Band Pass",
            FilterType::HighPass => "High Pass",
            FilterType::LowPass => "Low Pass",
        }
    }
}

/// Part of a channel that "reset" can restore alone.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Section {
    All,
    Peq,
    Hpf,
    Lpf,
    Limiter,
    Compressor,
    Sends,
    Fir,
}

impl Section {
    pub fn label(self) -> &'static str {
        match self {
            Section::All => "all settings",
            Section::Peq => "PEQ",
            Section::Hpf => "HPF",
            Section::Lpf => "LPF",
            Section::Limiter => "limiter",
            Section::Compressor => "compressor",
            Section::Sends => "routing",
            Section::Fir => "FIR",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Device {
    pub info: Info,
    pub settings: Settings,
    pub program: Program,
}

/// Identity and link status. Read-only for the GUI.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Info {
    pub model: Model,
    pub mac: String,
    pub ip: String,
    pub firmware: String,
    pub online: bool,
    pub synced: bool,
}

/// Unit-wide settings. Presets do not store them.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Settings {
    pub unit_name: String,
    pub standby: bool,
    /// Minutes without signal before standby; 0 disables it.
    pub auto_standby_min: f64,
    pub power_on_preset: Option<usize>,
    /// Switch to the analog input when the AES signal is lost.
    pub aes_failover: bool,
    pub network_mode: String,
    pub ip: String,
    pub netmask: String,
    pub gateway: String,
    pub pin_lock: bool,
    pub pin: String,
    pub access: String,
}

/// Everything a preset stores.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Program {
    pub inputs: [Channel; CHANNELS],
    pub outputs: [Channel; CHANNELS],
    /// Pair links: index 0 couples channels 1/2, index 1 couples 3/4.
    pub input_links: [bool; 2],
    pub output_links: [bool; 2],
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Channel {
    pub name: String,
    /// Inputs only.
    pub source: Option<String>,
    pub gain_db: f64,
    pub mute: bool,
    /// Outputs only: ALLControl shows no polarity switch on inputs.
    pub polarity_inverted: Option<bool>,
    pub delay_ms: f64,
    pub hpf: PassFilter,
    pub lpf: PassFilter,
    pub peq: [PeqBand; PEQ_BANDS],
    pub limiter: Limiter,
    pub compressor: Compressor,
    /// Outputs only: the level of each input in this output's mix.
    pub sends: Option<[MixSend; CHANNELS]>,
    /// Outputs of models with FIR only.
    pub fir: Option<Fir>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct PassFilter {
    pub enabled: bool,
    pub freq_hz: f64,
    /// One of [`catalog::PASS_KINDS`].
    pub kind: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct PeqBand {
    pub enabled: bool,
    pub kind: FilterType,
    pub freq_hz: f64,
    pub q: f64,
    pub gain_db: f64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Limiter {
    pub threshold_dbu: f64,
    pub attack_ms: f64,
    pub release_ms: f64,
}

/// The four-band compressor ("Open Compressor" popup).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Compressor {
    /// The "BLC" (band limited compressor) indicator. Whether it is a toggle on the unit is unknown.
    pub blc: bool,
    pub bands: [CompBand; COMP_BANDS],
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct CompBand {
    pub enabled: bool,
    /// One of [`catalog::COMP_FILTERS`].
    pub filter: String,
    pub freq_hz: f64,
    pub q: f64,
    pub threshold_dbu: f64,
    pub attack_ms: f64,
    pub release_ms: f64,
    pub ratio: f64,
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct MixSend {
    pub gain_db: f64,
    /// True when this input is not routed to the output.
    pub mute: bool,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Fir {
    pub enabled: bool,
    pub taps: u32,
    /// Where the loaded coefficients come from, for display.
    pub coefficients: String,
}

impl Device {
    /// Builds a unit with default settings and program for `info.model`.
    pub fn new(info: Info) -> Self {
        let settings = Settings {
            unit_name: format!("{:?}", info.model),
            standby: false,
            auto_standby_min: range("settings.auto_standby_min").default,
            power_on_preset: None,
            aes_failover: false,
            network_mode: catalog::NETWORK_MODES[0].to_owned(),
            ip: info.ip.clone(),
            netmask: "255.255.0.0".to_owned(),
            gateway: "0.0.0.0".to_owned(),
            pin_lock: false,
            pin: String::new(),
            access: catalog::ACCESS_LEVELS[0].to_owned(),
        };
        let program = Program::new(info.model);
        Device { info, settings, program }
    }

    /// Clamps every value to its range and checks option strings.
    /// Returns an error naming the first invalid field; `self` may then be partly clamped.
    pub fn normalize(&mut self) -> Result<(), String> {
        self.program.normalize(self.info.model)?;
        self.settings.normalize()
    }
}

impl Settings {
    fn normalize(&mut self) -> Result<(), String> {
        self.unit_name = clean_name(&self.unit_name, "Unit");
        self.auto_standby_min = range("settings.auto_standby_min").clamp(self.auto_standby_min);
        check_option("network mode", &self.network_mode, catalog::NETWORK_MODES)?;
        check_option("access level", &self.access, catalog::ACCESS_LEVELS)?;
        if self.network_mode == "Static" {
            for (field, value) in [("IP address", &self.ip), ("netmask", &self.netmask), ("gateway", &self.gateway)] {
                value
                    .parse::<Ipv4Addr>()
                    .map_err(|_| format!("{field} '{value}' is not an IPv4 address"))?;
            }
        }
        if self.pin_lock && !((4..=8).contains(&self.pin.len()) && self.pin.chars().all(|c| c.is_ascii_digit())) {
            return Err("the PIN must be 4 to 8 digits".to_owned());
        }
        if let Some(slot) = self.power_on_preset {
            if slot >= catalog::PRESET_SLOTS {
                return Err(format!("no preset slot {}", slot + 1));
            }
        }
        Ok(())
    }
}

impl Program {
    pub fn new(model: Model) -> Self {
        let bus = |bus| std::array::from_fn(|index| Channel::new(ChannelRef { bus, index }, model));
        Program { inputs: bus(Bus::Inputs), outputs: bus(Bus::Outputs), input_links: [false; 2], output_links: [false; 2] }
    }

    pub fn bus(&self, bus: Bus) -> &[Channel; CHANNELS] {
        match bus {
            Bus::Inputs => &self.inputs,
            Bus::Outputs => &self.outputs,
        }
    }

    pub fn bus_mut(&mut self, bus: Bus) -> &mut [Channel; CHANNELS] {
        match bus {
            Bus::Inputs => &mut self.inputs,
            Bus::Outputs => &mut self.outputs,
        }
    }

    pub fn links(&self, bus: Bus) -> [bool; 2] {
        match bus {
            Bus::Inputs => self.input_links,
            Bus::Outputs => self.output_links,
        }
    }

    pub fn channel(&self, at: ChannelRef) -> &Channel {
        &self.bus(at.bus)[at.index]
    }

    pub fn channel_mut(&mut self, at: ChannelRef) -> &mut Channel {
        &mut self.bus_mut(at.bus)[at.index]
    }

    pub fn is_linked(&self, at: ChannelRef) -> bool {
        self.links(at.bus)[at.index / 2]
    }

    /// Copies channel `at` onto its link partner. The partner keeps its own fields, see [`Channel::adopt`].
    pub fn mirror(&mut self, at: ChannelRef) {
        let src = self.channel(at).clone();
        let partner = self.channel_mut(at.partner());
        *partner = partner.adopt(&src);
    }

    /// Pastes `src` into channel `at` like [`Channel::adopt`], then into its partner if linked.
    pub fn paste(&mut self, at: ChannelRef, src: &Channel) {
        let ch = self.channel_mut(at);
        *ch = ch.adopt(src);
        if self.is_linked(at) {
            self.mirror(at);
        }
    }

    /// Restores `section` of channel `at` to the defaults of `model`, then mirrors it if linked.
    /// `Section::All` keeps the channel's own fields, so a reset never unmutes or reroutes.
    pub fn reset(&mut self, at: ChannelRef, section: Section, model: Model) {
        let d = Channel::new(at, model);
        let ch = self.channel_mut(at);
        match section {
            Section::All => *ch = ch.adopt(&d),
            Section::Peq => ch.peq = d.peq,
            Section::Hpf => ch.hpf = d.hpf,
            Section::Lpf => ch.lpf = d.lpf,
            Section::Limiter => ch.limiter = d.limiter,
            Section::Compressor => ch.compressor = d.compressor,
            Section::Sends => ch.sends = d.sends,
            Section::Fir => ch.fir = d.fir,
        }
        if section != Section::Sends && self.is_linked(at) {
            self.mirror(at);
        }
    }

    /// Clamps every channel and makes bus-specific blocks match `model`: inputs have a source,
    /// outputs have sends, and outputs have FIR only on models with FIR.
    pub fn normalize(&mut self, model: Model) -> Result<(), String> {
        for (bus, channels) in [(Bus::Inputs, &mut self.inputs), (Bus::Outputs, &mut self.outputs)] {
            for (index, ch) in channels.iter_mut().enumerate() {
                ch.normalize(ChannelRef { bus, index }, model).map_err(|e| format!("{}: {e}", bus.label(index)))?;
            }
        }
        Ok(())
    }
}

impl Channel {
    /// Builds the default channel `at` of a `model` unit. Outputs route their own-numbered input.
    pub fn new(at: ChannelRef, model: Model) -> Self {
        let outputs = at.bus == Bus::Outputs;
        let pass = |key: &str| PassFilter { enabled: false, freq_hz: range(key).default, kind: PASS_DEFAULT_KIND.to_owned() };
        Channel {
            name: at.label(),
            source: (!outputs).then(|| catalog::INPUT_SOURCES[0].to_owned()),
            gain_db: range("channel.gain_db").default,
            mute: false,
            polarity_inverted: outputs.then_some(false),
            delay_ms: range("channel.delay_ms").default,
            hpf: pass("hpf.freq_hz"),
            lpf: pass("lpf.freq_hz"),
            peq: default_peq(),
            limiter: Limiter {
                threshold_dbu: range("limiter.threshold_dbu").default,
                attack_ms: range("limiter.attack_ms").default,
                release_ms: range("limiter.release_ms").default,
            },
            compressor: Compressor { blc: false, bands: std::array::from_fn(|_| CompBand::default()) },
            sends: outputs.then(|| {
                std::array::from_fn(|i| MixSend { gain_db: range("send.gain_db").default, mute: i != at.index })
            }),
            fir: (outputs && model.has_fir()).then(|| Fir {
                enabled: false,
                taps: FIR_DEFAULT_TAPS,
                coefficients: "None".to_owned(),
            }),
        }
    }

    /// Returns `src` with this channel's own fields kept: name, mute, source and sends.
    /// FIR is taken from `src` only if this channel has a FIR block.
    /// Links, paste and reset go through here, so they never unmute an output or change its routing.
    pub fn adopt(&self, src: &Channel) -> Channel {
        Channel {
            name: self.name.clone(),
            mute: self.mute,
            source: self.source.clone(),
            sends: self.sends,
            fir: self.fir.as_ref().map(|own| src.fir.clone().unwrap_or_else(|| own.clone())),
            ..src.clone()
        }
    }

    fn normalize(&mut self, at: ChannelRef, model: Model) -> Result<(), String> {
        let d = Channel::new(at, model);
        self.name = clean_name(&self.name, &d.name);
        self.gain_db = range("channel.gain_db").clamp(self.gain_db);
        self.delay_ms = range("channel.delay_ms").clamp(self.delay_ms);
        self.hpf.normalize("HPF", "hpf.freq_hz")?;
        self.lpf.normalize("LPF", "lpf.freq_hz")?;
        for band in &mut self.peq {
            band.freq_hz = range("peq.freq_hz").clamp(band.freq_hz);
            band.q = range("peq.q").clamp(band.q);
            band.gain_db = range("peq.gain_db").clamp(band.gain_db);
        }
        self.limiter.threshold_dbu = range("limiter.threshold_dbu").clamp(self.limiter.threshold_dbu);
        self.limiter.attack_ms = range("limiter.attack_ms").clamp(self.limiter.attack_ms);
        self.limiter.release_ms = range("limiter.release_ms").clamp(self.limiter.release_ms);
        for band in &mut self.compressor.bands {
            band.normalize()?;
        }
        self.source = match (d.source, self.source.take()) {
            (None, _) => None,
            (Some(default), None) => Some(default),
            (Some(_), Some(source)) => {
                check_option("source", &source, catalog::INPUT_SOURCES)?;
                Some(source)
            }
        };
        self.polarity_inverted = d.polarity_inverted.map(|default| self.polarity_inverted.unwrap_or(default));
        self.sends = d.sends.map(|default| {
            let mut sends = self.sends.unwrap_or(default);
            for send in &mut sends {
                send.gain_db = range("send.gain_db").clamp(send.gain_db);
            }
            sends
        });
        self.fir = match (d.fir, self.fir.take()) {
            (None, _) => None,
            (Some(default), None) => Some(default),
            (Some(_), Some(fir)) => {
                if !catalog::FIR_TAPS.contains(&fir.taps) {
                    return Err(format!("FIR length {} is not one of {:?}", fir.taps, catalog::FIR_TAPS));
                }
                Some(fir)
            }
        };
        Ok(())
    }
}

impl PassFilter {
    fn normalize(&mut self, label: &str, key: &str) -> Result<(), String> {
        self.freq_hz = range(key).clamp(self.freq_hz);
        check_option(&format!("{label} type"), &self.kind, catalog::PASS_KINDS)
    }
}

impl Default for CompBand {
    fn default() -> Self {
        CompBand {
            enabled: false,
            filter: catalog::COMP_FILTERS[0].to_owned(),
            freq_hz: range("comp.freq_hz").default,
            q: range("comp.q").default,
            threshold_dbu: range("comp.threshold_dbu").default,
            attack_ms: range("comp.attack_ms").default,
            release_ms: range("comp.release_ms").default,
            ratio: range("comp.ratio").default,
        }
    }
}

impl CompBand {
    fn normalize(&mut self) -> Result<(), String> {
        self.freq_hz = range("comp.freq_hz").clamp(self.freq_hz);
        self.q = range("comp.q").clamp(self.q);
        self.threshold_dbu = range("comp.threshold_dbu").clamp(self.threshold_dbu);
        self.attack_ms = range("comp.attack_ms").clamp(self.attack_ms);
        self.release_ms = range("comp.release_ms").clamp(self.release_ms);
        self.ratio = range("comp.ratio").clamp(self.ratio);
        check_option("compressor filter", &self.filter, catalog::COMP_FILTERS)
    }
}

/// Returns the PEQ of a new channel: flat bells at octaves from 20 Hz.
pub fn default_peq() -> [PeqBand; PEQ_BANDS] {
    PEQ_DEFAULT_HZ.map(|freq_hz| PeqBand {
        enabled: true,
        kind: FilterType::Bell,
        freq_hz,
        q: range("peq.q").default,
        gain_db: range("peq.gain_db").default,
    })
}

/// Returns `name` trimmed and cut to [`catalog::NAME_MAX`] characters. If it is empty, returns `fallback`.
pub fn clean_name(name: &str, fallback: &str) -> String {
    let name: String = name.trim().chars().take(catalog::NAME_MAX).collect();
    if name.is_empty() {
        fallback.to_owned()
    } else {
        name
    }
}

fn check_option(field: &str, value: &str, options: &[&str]) -> Result<(), String> {
    if options.contains(&value) {
        Ok(())
    } else {
        Err(format!("{field} '{value}' is not one of: {}", options.join(", ")))
    }
}
