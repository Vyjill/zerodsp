//! The session: the units the GUI talks to, with undo, preset memories and a channel clipboard.
//!
//! Every GUI action is one [`Op`]. A unit is either a mock, which exists only here, or a live unit
//! reached through a [`Link`]. On a live unit, each op ends by sending the controls it changed,
//! as [`wire::changes`] lists them. Unit state cannot be read back: replies are not decoded.

use std::time::{Duration, Instant};

use zerodsp::Command;
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::catalog;
use crate::link::{Link, Status};
use crate::model::{clean_name, Bus, Channel, ChannelRef, Device, FilterType, Info, MixSend, Model, PassFilter, Program, Section};
use crate::sim::{self, Meters};
use crate::wire;

const UNDO_DEPTH: usize = 200;
/// Edits of the same fields closer together than this merge into one undo step, so a drag is one step.
const COALESCE: Duration = Duration::from_millis(1000);
/// Pointer prefixes the GUI may write. `/info` is read-only.
const WRITABLE: [&str; 2] = ["/program/", "/settings/"];
/// Channel fields a linked partner keeps as its own. See [`Channel::adopt`].
const OWN_FIELDS: [&str; 4] = ["name", "mute", "source", "sends"];
const FILE_FORMAT: &str = "zerodsp-mock-program";
/// What versions 0.1.x wrote in `format`. Import still reads their files.
const OLD_FILE_FORMAT: &str = "admark-mock-program";
/// Labels a status message lists before it says "and N more".
const LIST_MAX: usize = 3;

/// One write: `value` goes to the JSON pointer `pointer` inside [`Device`].
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Change {
    pub pointer: String,
    pub value: Value,
}

/// A GUI action, as sent by the front end: `{"op": "set", "pointer": …, "value": …}`.
#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Op {
    Set { pointer: String, value: Value },
    /// Several writes as one undo step, e.g. frequency and gain while dragging an EQ point.
    SetMany { changes: Vec<Change> },
    Undo,
    Redo,
    Copy { channel: ChannelRef },
    Paste { channel: ChannelRef },
    Reset { channel: ChannelRef, section: Section },
    StorePreset { slot: usize, name: String },
    RenamePreset { slot: usize, name: String },
    RecallPreset { slot: usize },
    ClearPreset { slot: usize },
    /// Loads a program file written by [`Session::export_program`].
    Import { json: String },
    Identify,
}

/// What the GUI renders after each operation.
#[derive(Clone, Debug, Serialize)]
pub struct View {
    pub device: Device,
    /// Name of each preset slot; `None` for an empty slot.
    pub presets: Vec<Option<String>>,
    pub active_preset: Option<usize>,
    /// True when the program differs from the active preset.
    pub modified: bool,
    pub can_undo: bool,
    pub can_redo: bool,
    /// Label of the copied channel, if any.
    pub clipboard: Option<String>,
    /// Outcome of the operation, for the status bar. Empty for plain edits.
    pub message: String,
    /// The connection, for a live unit. `None` for a mock.
    pub link: Option<LinkView>,
}

/// The connection to a live unit, as the GUI shows it.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct LinkView {
    pub address: String,
    #[serde(flatten)]
    pub status: Status,
    /// True if frames never seen in a capture are sent. See [`zerodsp::Command::verified`].
    pub unverified: bool,
    /// Commands not sent because they are unverified and `unverified` is off.
    pub held: u64,
    /// PEQ bands whose frames are held back, as JSON pointers: see [`wire::unverified_bands`]. Empty if `unverified`.
    pub held_bands: Vec<String>,
}

/// One line of the device list.
#[derive(Clone, Debug, Serialize)]
pub struct Summary {
    pub id: String,
    pub model: Model,
    pub unit_name: String,
    pub ip: String,
    pub online: bool,
    pub synced: bool,
    pub standby: bool,
    pub link: Option<LinkView>,
}

#[derive(Serialize, Deserialize)]
struct ProgramFile {
    format: String,
    version: u32,
    model: Model,
    program: Program,
}

#[derive(Clone, Debug)]
struct Clip {
    label: String,
    channel: Channel,
}

#[derive(Clone, Debug)]
struct Preset {
    name: String,
    program: Program,
}

struct Unit {
    /// The mock's MAC address, or the live unit's address as typed.
    id: String,
    device: Device,
    remote: Option<Remote>,
    presets: Vec<Option<Preset>>,
    active_preset: Option<usize>,
    undo: Vec<Device>,
    redo: Vec<Device>,
    last_edit: Option<(String, Instant)>,
}

/// What a live unit adds to a [`Unit`]: its link, and which commands it may send.
struct Remote {
    address: String,
    link: Link,
    unverified: bool,
    held: u64,
}

pub struct Session {
    units: Vec<Unit>,
    clipboard: Option<Clip>,
}

impl Session {
    /// Two units matching the captured AD42 and AD442. Some values come from the GUI screenshots.
    pub fn mock() -> Self {
        let info = |model, mac: &str, ip: &str| Info {
            model,
            mac: mac.to_owned(),
            ip: ip.to_owned(),
            firmware: "unknown".to_owned(),
            online: true,
            synced: true,
        };
        let mut ad42 = Device::new(info(Model::AD42, "b8:96:74:02:d0:7d", "169.254.107.75"));
        ad42.program.output_links = [true, false];
        let mut ad442 = Device::new(info(Model::AD442, "b8:96:74:02:a1:58", "169.254.247.227"));
        seed_ad442_output3(&mut ad442.program);
        Session { units: vec![Unit::new(ad42, None), Unit::new(ad442, None)], clipboard: None }
    }

    /// Adds the live `model` unit at `address`: an IP address, a name, or `host:port`. Returns its id.
    ///
    /// The unit's settings cannot be read: the GUI starts from the defaults and sends only what changes.
    /// If `unverified`, frames never seen in a capture are sent too. If `address` is already connected,
    /// returns its id and changes nothing. Returns an error if `address` does not resolve.
    pub fn connect(&mut self, address: &str, model: Model, unverified: bool) -> Result<String, String> {
        let address = address.trim();
        if address.is_empty() {
            return Err("type the unit's address".to_owned());
        }
        if self.units.iter().any(|u| u.id == address) {
            return Ok(address.to_owned());
        }
        let link = Link::open(address)?;
        let info = Info {
            model,
            mac: "unknown".to_owned(),
            ip: address.to_owned(),
            firmware: "unknown".to_owned(),
            online: false,
            synced: false,
        };
        let remote = Remote { address: address.to_owned(), link, unverified, held: 0 };
        self.units.push(Unit::new(Device::new(info), Some(remote)));
        Ok(address.to_owned())
    }

    /// Closes the connection to live unit `id` and removes it from the session. Mocks cannot be removed.
    pub fn disconnect(&mut self, id: &str) -> Result<(), String> {
        let at = self.units.iter().position(|u| u.id == id).ok_or_else(|| format!("unknown unit {id}"))?;
        if self.units[at].remote.is_none() {
            return Err("a mock unit has no connection to close".to_owned());
        }
        self.units.remove(at);
        Ok(())
    }

    /// Sends every control of live unit `id` that a frame can set, so that the unit matches the GUI.
    pub fn send_all(&mut self, id: &str) -> Result<View, String> {
        let clip = self.clipboard.clone();
        let unit = self.unit_mut(id)?;
        let all = wire::controls(&unit.device.program);
        let count = all.len();
        let remote = unit.remote.as_mut().ok_or("a mock unit has nothing to send to")?;
        let held = remote.send(all);
        let message = join([format!("Sending {} controls to the unit.", count - held.len()), held_note(&held)]);
        Ok(unit.view(message, clip.as_ref()))
    }

    /// Sets whether live unit `id` sends frames never seen in a capture. Only later changes are affected.
    pub fn set_unverified(&mut self, id: &str, on: bool) -> Result<View, String> {
        let clip = self.clipboard.clone();
        let unit = self.unit_mut(id)?;
        unit.remote.as_mut().ok_or("a mock unit sends no frames")?.unverified = on;
        let message = if on {
            "Unverified frames are sent from now on. Send all to send the ones held back."
        } else {
            "Unverified frames are held back from now on."
        };
        Ok(unit.view(message.to_owned(), clip.as_ref()))
    }

    pub fn summaries(&self) -> Vec<Summary> {
        self.units
            .iter()
            .map(|u| {
                let info = u.info();
                let settings = &u.device.settings;
                Summary {
                    id: u.id.clone(),
                    model: info.model,
                    unit_name: settings.unit_name.clone(),
                    ip: info.ip,
                    online: info.online,
                    synced: info.synced,
                    standby: settings.standby,
                    link: u.remote.as_ref().map(|r| r.view(&u.device.program)),
                }
            })
            .collect()
    }

    pub fn view(&self, id: &str) -> Result<View, String> {
        Ok(self.unit(id)?.view(String::new(), self.clipboard.as_ref()))
    }

    /// Applies `op` to unit `id` and returns the new view. On error the unit is unchanged.
    /// On a live unit, then sends the controls that `op` changed.
    pub fn apply(&mut self, id: &str, op: Op) -> Result<View, String> {
        let clip = self.clipboard.clone();
        let unit = self.unit_mut(id)?;
        if unit.remote.is_some() && matches!(op, Op::Identify) {
            return Ok(unit.view("No command is known for Identify yet: nothing was sent.".to_owned(), clip.as_ref()));
        }
        let before = unit.device.clone();
        let (message, copied) = unit.apply(op, clip.as_ref())?;
        let message = unit.push(&before, message);
        if copied.is_some() {
            self.clipboard = copied;
        }
        Ok(self.unit(id)?.view(message, self.clipboard.as_ref()))
    }

    /// Returns simulated meters of mock unit `id` at time `t` seconds. Returns an error for a live unit:
    /// its meter format is not decoded.
    pub fn meters(&self, id: &str, t: f64) -> Result<Meters, String> {
        let unit = self.unit(id)?;
        if unit.remote.is_some() {
            return Err("the unit's meters are not decoded yet".to_owned());
        }
        Ok(sim::meters(&unit.device, t))
    }

    /// Returns the program of unit `id` as a JSON file that [`Op::Import`] reads back.
    pub fn export_program(&self, id: &str) -> Result<String, String> {
        let d = &self.unit(id)?.device;
        let file = ProgramFile {
            format: FILE_FORMAT.to_owned(),
            version: 1,
            model: d.info.model,
            program: d.program.clone(),
        };
        serde_json::to_string_pretty(&file).map_err(|e| e.to_string())
    }

    fn unit(&self, id: &str) -> Result<&Unit, String> {
        self.units.iter().find(|u| u.id == id).ok_or_else(|| format!("unknown unit {id}"))
    }

    fn unit_mut(&mut self, id: &str) -> Result<&mut Unit, String> {
        self.units.iter_mut().find(|u| u.id == id).ok_or_else(|| format!("unknown unit {id}"))
    }
}

impl Remote {
    /// Sends `commands`, except the unverified ones if `self.unverified` is off. Returns the labels of those held back.
    fn send(&mut self, commands: Vec<Command>) -> Vec<String> {
        let (sent, held): (Vec<Command>, Vec<Command>) = commands.into_iter().partition(|c| self.unverified || c.verified());
        self.link.send(sent);
        self.held += held.len() as u64;
        held.iter().map(wire::label).collect()
    }

    fn view(&self, program: &Program) -> LinkView {
        LinkView {
            address: self.address.clone(),
            status: self.link.status(),
            unverified: self.unverified,
            held: self.held,
            held_bands: if self.unverified { Vec::new() } else { wire::unverified_bands(program) },
        }
    }
}

impl Unit {
    fn new(device: Device, remote: Option<Remote>) -> Self {
        Unit {
            id: remote.as_ref().map_or_else(|| device.info.mac.clone(), |r| r.address.clone()),
            device,
            remote,
            presets: vec![None; catalog::PRESET_SLOTS],
            active_preset: None,
            undo: Vec::new(),
            redo: Vec::new(),
            last_edit: None,
        }
    }

    /// Returns the identity of this unit, with a live unit's connection state.
    fn info(&self) -> Info {
        let mut info = self.device.info.clone();
        if let Some(remote) = &self.remote {
            let status = remote.link.status();
            info.online = status.online;
            info.synced = status.online && status.pending == 0;
        }
        info
    }

    /// Sends what changed since `before` to a live unit. Returns `message`, followed by what was not sent.
    fn push(&mut self, before: &Device, message: String) -> String {
        let Some(remote) = &mut self.remote else { return message };
        let (old, new) = (&before.program, &self.device.program);
        let held = remote.send(wire::changes(old, new));
        let local = wire::local_changes(old, new) || before.settings != self.device.settings;
        let local = if local { "Kept in the GUI: no command is known for this setting yet." } else { "" };
        join([message, held_note(&held), local.to_owned()])
    }

    fn view(&self, message: String, clipboard: Option<&Clip>) -> View {
        let mut device = self.device.clone();
        device.info = self.info();
        View {
            device,
            presets: self.presets.iter().map(|p| p.as_ref().map(|p| p.name.clone())).collect(),
            active_preset: self.active_preset,
            modified: self
                .active_preset
                .and_then(|slot| self.presets[slot].as_ref())
                .is_some_and(|p| p.program != self.device.program),
            can_undo: !self.undo.is_empty(),
            can_redo: !self.redo.is_empty(),
            clipboard: clipboard.map(|c| c.label.clone()),
            message,
            link: self.remote.as_ref().map(|r| r.view(&self.device.program)),
        }
    }

    /// Applies `op`. Returns the status message and, for [`Op::Copy`], the new clipboard content.
    fn apply(&mut self, op: Op, clipboard: Option<&Clip>) -> Result<(String, Option<Clip>), String> {
        let model = self.device.info.model;
        let message = match op {
            Op::Set { pointer, value } => {
                self.set(&[Change { pointer, value }])?;
                String::new()
            }
            Op::SetMany { changes } => {
                self.set(&changes)?;
                String::new()
            }
            Op::Undo => self.step(true),
            Op::Redo => self.step(false),
            Op::Copy { channel } => {
                let ch = self.device.program.channel(channel.check()?).clone();
                let label = format!("{} · {}", channel.label(), ch.name);
                return Ok((format!("Copied {label}"), Some(Clip { label, channel: ch })));
            }
            Op::Paste { channel } => {
                let clip = clipboard.ok_or("the clipboard is empty")?;
                let mut next = self.device.clone();
                next.program.paste(channel.check()?, &clip.channel);
                self.commit_checked(next, None)?;
                format!("Pasted {} into {}", clip.label, channel.label())
            }
            Op::Reset { channel, section } => {
                let mut next = self.device.clone();
                next.program.reset(channel.check()?, section, model);
                self.commit_checked(next, None)?;
                format!("Reset {} of {}", section.label(), channel.label())
            }
            Op::StorePreset { slot, name } => {
                let name = clean_name(&name, &format!("Preset {}", slot + 1));
                *self.slot_mut(slot)? = Some(Preset { name: name.clone(), program: self.device.program.clone() });
                self.active_preset = Some(slot);
                format!("Stored preset {} “{name}”", slot + 1)
            }
            Op::RenamePreset { slot, name } => {
                let preset = self.slot_mut(slot)?.as_mut().ok_or_else(|| format!("preset {} is empty", slot + 1))?;
                preset.name = clean_name(&name, &preset.name);
                format!("Renamed preset {} to “{}”", slot + 1, preset.name)
            }
            Op::RecallPreset { slot } => {
                let preset = self.slot_mut(slot)?.clone().ok_or_else(|| format!("preset {} is empty", slot + 1))?;
                let mut next = self.device.clone();
                next.program = preset.program;
                self.commit_checked(next, None)?;
                self.active_preset = Some(slot);
                format!("Recalled preset {} “{}”", slot + 1, preset.name)
            }
            Op::ClearPreset { slot } => {
                *self.slot_mut(slot)? = None;
                if self.active_preset == Some(slot) {
                    self.active_preset = None;
                }
                format!("Cleared preset {}", slot + 1)
            }
            Op::Import { json } => {
                let file: ProgramFile = serde_json::from_str(&json).map_err(|e| format!("not a program file: {e}"))?;
                if file.format != FILE_FORMAT && file.format != OLD_FILE_FORMAT {
                    return Err(format!("unknown file format '{}'", file.format));
                }
                let mut next = self.device.clone();
                next.program = file.program;
                self.commit_checked(next, None)?;
                self.active_preset = None;
                if file.model == model {
                    "Imported program".to_owned()
                } else {
                    format!("Imported an {:?} program; blocks the {:?} lacks were dropped", file.model, model)
                }
            }
            Op::Identify => format!("{} is blinking its front-panel LEDs (mock)", self.device.settings.unit_name),
        };
        Ok((message, None))
    }

    /// Writes every change, follows pair links, validates, then commits as one undo step.
    fn set(&mut self, changes: &[Change]) -> Result<(), String> {
        let mut doc = serde_json::to_value(&self.device).map_err(|e| e.to_string())?;
        for c in changes {
            if !WRITABLE.iter().any(|prefix| c.pointer.starts_with(prefix)) {
                return Err(format!("{} is read-only", c.pointer));
            }
            *doc.pointer_mut(&c.pointer).ok_or_else(|| format!("unknown parameter {}", c.pointer))? = c.value.clone();
        }
        let mut next: Device = serde_json::from_value(doc).map_err(|e| format!("invalid value: {e}"))?;
        for c in changes {
            follow_links(&mut next.program, &c.pointer);
        }
        let key = changes.iter().map(|c| c.pointer.as_str()).collect::<Vec<_>>().join("|");
        self.commit_checked(next, Some(key))
    }

    fn commit_checked(&mut self, mut next: Device, key: Option<String>) -> Result<(), String> {
        next.normalize()?;
        if next == self.device {
            return Ok(());
        }
        let merge = matches!((&self.last_edit, &key), (Some((last, at)), Some(k)) if last == k && at.elapsed() < COALESCE);
        if !merge {
            self.undo.push(self.device.clone());
            if self.undo.len() > UNDO_DEPTH {
                self.undo.remove(0);
            }
        }
        self.redo.clear();
        self.last_edit = key.map(|k| (k, Instant::now()));
        self.device = next;
        Ok(())
    }

    /// Undoes one step if `back`, else redoes one.
    fn step(&mut self, back: bool) -> String {
        let (from, to) = if back { (&mut self.undo, &mut self.redo) } else { (&mut self.redo, &mut self.undo) };
        let Some(previous) = from.pop() else {
            return if back { "Nothing to undo" } else { "Nothing to redo" }.to_owned();
        };
        to.push(std::mem::replace(&mut self.device, previous));
        self.last_edit = None;
        if back { "Undone" } else { "Redone" }.to_owned()
    }

    fn slot_mut(&mut self, slot: usize) -> Result<&mut Option<Preset>, String> {
        self.presets.get_mut(slot).ok_or_else(|| format!("no preset slot {}", slot + 1))
    }
}

/// Returns the status note for commands held back as unverified, listed by `labels`. Empty if there are none.
fn held_note(labels: &[String]) -> String {
    if labels.is_empty() {
        return String::new();
    }
    let more = labels.len().saturating_sub(LIST_MAX);
    let tail = if more > 0 { format!(" and {more} more") } else { String::new() };
    format!(
        "Not sent, never seen in a capture: {}{tail}. Allow unverified frames on the Unit page to send them.",
        labels[..labels.len().min(LIST_MAX)].join(", ")
    )
}

/// Joins the non-empty `parts` with a space.
fn join<const N: usize>(parts: [String; N]) -> String {
    parts.into_iter().filter(|p| !p.is_empty()).collect::<Vec<_>>().join(" ")
}

/// Mirrors a write at `pointer` to the link partner when the channel is linked,
/// and copies channel 1 (or 3) onto its partner when a link is switched on.
fn follow_links(program: &mut Program, pointer: &str) {
    let mut parts = pointer.split('/').skip(1);
    if parts.next() != Some("program") {
        return;
    }
    let block = parts.next();
    let index = parts.next().and_then(|s| s.parse::<usize>().ok());
    let field = parts.next();
    let bus = match block {
        Some("inputs" | "input_links") => Bus::Inputs,
        Some("outputs" | "output_links") => Bus::Outputs,
        _ => return,
    };
    let Some(index) = index else { return };
    if block.is_some_and(|b| b.ends_with("_links")) {
        if program.links(bus)[index] {
            program.mirror(ChannelRef { bus, index: 2 * index });
        }
        return;
    }
    let at = ChannelRef { bus, index };
    if program.is_linked(at) && !field.is_some_and(|f| OWN_FIELDS.contains(&f)) {
        program.mirror(at);
    }
}

/// Sets AD442 Output 3 as in the screenshot `docs/figures/ad442_output3.png`.
fn seed_ad442_output3(program: &mut Program) {
    let ch = &mut program.outputs[2];
    ch.gain_db = -30.0;
    let pass = |freq_hz| PassFilter { enabled: true, freq_hz, kind: "Linkwitz-Riley 24 dB".to_owned() };
    ch.hpf = pass(220.0);
    ch.lpf = pass(1200.0);
    let first_bands = [
        (35.0, 3.0, FilterType::Bell),
        (40.0, 1.0, FilterType::Bell),
        (80.0, 1.0, FilterType::Bell),
        (615.0, 3.0, FilterType::LowShelf),
        (320.0, 1.0, FilterType::Bell),
    ];
    for (band, (freq_hz, q, kind)) in ch.peq.iter_mut().zip(first_bands) {
        band.freq_hz = freq_hz;
        band.q = q;
        band.kind = kind;
    }
    ch.limiter.threshold_dbu = 8.0;
    let route = |mute| MixSend { gain_db: 0.0, mute };
    ch.sends = Some([route(false), route(false), route(true), route(true)]);
    let band = &mut ch.compressor.bands[0];
    band.enabled = true;
    band.threshold_dbu = -12.6;
    band.attack_ms = 10.0;
    band.release_ms = 32.0;
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    const AD42: &str = "b8:96:74:02:d0:7d";
    const AD442: &str = "b8:96:74:02:a1:58";

    fn set(s: &mut Session, id: &str, pointer: &str, value: Value) -> Result<View, String> {
        s.apply(id, Op::Set { pointer: pointer.into(), value })
    }

    fn out(index: usize) -> ChannelRef {
        ChannelRef { bus: Bus::Outputs, index }
    }

    #[test]
    fn mock_units_are_already_normalized() {
        let s = Session::mock();
        for unit in s.summaries() {
            let device = s.view(&unit.id).unwrap().device;
            let mut copy = device.clone();
            copy.normalize().unwrap();
            assert_eq!(copy, device);
        }
    }

    #[test]
    fn set_clamps_to_the_range() {
        let mut s = Session::mock();
        let v = set(&mut s, AD442, "/program/inputs/0/gain_db", json!(30.0)).unwrap();
        assert_eq!(v.device.program.inputs[0].gain_db, 12.0);
    }

    #[test]
    fn set_rejects_bad_writes_and_leaves_the_unit_alone() {
        let mut s = Session::mock();
        let before = s.view(AD42).unwrap().device;
        assert!(set(&mut s, AD42, "/program/inputs/0/gain_db", json!("loud")).is_err());
        assert!(set(&mut s, AD42, "/program/inputs/0/volume", json!(1.0)).is_err());
        assert!(set(&mut s, AD42, "/info/ip", json!("10.0.0.1")).is_err());
        assert!(set(&mut s, AD42, "/program/outputs/0/hpf/kind", json!("Chebyshev")).is_err());
        assert_eq!(s.view(AD42).unwrap().device, before);
    }

    #[test]
    fn linked_pair_follows_except_own_fields() {
        let mut s = Session::mock();
        set(&mut s, AD42, "/program/outputs/0/peq/2/gain_db", json!(-6.0)).unwrap();
        set(&mut s, AD42, "/program/outputs/0/mute", json!(true)).unwrap();
        let v = set(&mut s, AD42, "/program/outputs/0/name", json!("Left")).unwrap();
        let [o1, o2, o3, _] = &v.device.program.outputs;
        assert_eq!(o2.peq[2].gain_db, -6.0);
        assert_eq!((o2.mute, o2.name.as_str()), (false, "Out 2"));
        assert_eq!((o1.mute, o1.name.as_str()), (true, "Left"));
        assert_eq!(o3.peq[2].gain_db, 0.0);
    }

    #[test]
    fn a_whole_peq_is_one_write_and_follows_links() {
        let mut s = Session::mock();
        let mut peq = serde_json::to_value(crate::model::default_peq()).unwrap();
        peq[0] = json!({"enabled": true, "kind": "Bell", "freq_hz": 59.5, "q": 2.786, "gain_db": -8.1});
        let v = set(&mut s, AD42, "/program/outputs/0/peq", peq).unwrap();
        let band = &v.device.program.outputs[1].peq[0];
        assert_eq!((band.freq_hz, band.q, band.gain_db), (60.0, 2.8, -8.1), "Out 2 is linked to Out 1");
        let v = s.apply(AD42, Op::Undo).unwrap();
        assert!(!v.can_undo);
    }

    #[test]
    fn switching_a_link_on_copies_the_first_channel() {
        let mut s = Session::mock();
        set(&mut s, AD442, "/program/inputs/0/delay_ms", json!(2.0)).unwrap();
        let v = set(&mut s, AD442, "/program/input_links/0", json!(true)).unwrap();
        assert_eq!(v.device.program.inputs[1].delay_ms, 2.0);
        assert_eq!(v.device.program.inputs[1].name, "In 2");
    }

    #[test]
    fn a_drag_is_one_undo_step() {
        let mut s = Session::mock();
        for gain in [-1.0, -2.0, -3.0] {
            set(&mut s, AD42, "/program/inputs/0/gain_db", json!(gain)).unwrap();
        }
        set(&mut s, AD42, "/program/inputs/1/gain_db", json!(-4.0)).unwrap();
        s.apply(AD42, Op::Undo).unwrap();
        let v = s.apply(AD42, Op::Undo).unwrap();
        assert_eq!(v.device.program.inputs[0].gain_db, 0.0);
        assert!(!v.can_undo);
        let v = s.apply(AD42, Op::Redo).unwrap();
        assert_eq!(v.device.program.inputs[0].gain_db, -3.0);
    }

    #[test]
    fn presets_track_modification() {
        let mut s = Session::mock();
        s.apply(AD42, Op::StorePreset { slot: 2, name: "  Main PA ".into() }).unwrap();
        let v = set(&mut s, AD42, "/program/inputs/0/gain_db", json!(-5.0)).unwrap();
        assert_eq!((v.active_preset, v.modified), (Some(2), true));
        assert_eq!(v.presets[2].as_deref(), Some("Main PA"));
        let v = s.apply(AD42, Op::RecallPreset { slot: 2 }).unwrap();
        assert_eq!((v.device.program.inputs[0].gain_db, v.modified), (0.0, false));
        assert!(s.apply(AD42, Op::RecallPreset { slot: 3 }).is_err());
    }

    #[test]
    fn paste_keeps_name_mute_and_routing() {
        let mut s = Session::mock();
        set(&mut s, AD442, "/program/outputs/0/peq/0/gain_db", json!(6.0)).unwrap();
        set(&mut s, AD442, "/program/outputs/3/mute", json!(true)).unwrap();
        s.apply(AD442, Op::Copy { channel: out(0) }).unwrap();
        let v = s.apply(AD442, Op::Paste { channel: out(3) }).unwrap();
        let o4 = &v.device.program.outputs[3];
        assert_eq!(o4.peq[0].gain_db, 6.0);
        assert_eq!((o4.name.as_str(), o4.mute), ("Out 4", true));
        let sends = o4.sends.unwrap();
        assert!(!sends[3].mute && sends[0].mute);
        assert_eq!(v.clipboard.as_deref(), Some("Out 1 · Out 1"));
    }

    #[test]
    fn inputs_have_no_polarity_even_after_a_paste_from_an_output() {
        let mut s = Session::mock();
        set(&mut s, AD42, "/program/outputs/0/polarity_inverted", json!(true)).unwrap();
        s.apply(AD42, Op::Copy { channel: out(0) }).unwrap();
        let v = s.apply(AD42, Op::Paste { channel: ChannelRef { bus: Bus::Inputs, index: 0 } }).unwrap();
        assert_eq!(v.device.program.inputs[0].polarity_inverted, None);
        assert_eq!(v.device.program.outputs[1].polarity_inverted, Some(true), "Out 2 is linked to Out 1");
    }

    #[test]
    fn reset_restores_a_section_only() {
        let mut s = Session::mock();
        let v = s.apply(AD442, Op::Reset { channel: out(2), section: Section::Hpf }).unwrap();
        let o3 = &v.device.program.outputs[2];
        assert!(!o3.hpf.enabled);
        assert!(o3.lpf.enabled);
        assert_eq!(o3.gain_db, -30.0);
    }

    #[test]
    fn importing_an_ad442_program_into_an_ad42_drops_fir() {
        let mut s = Session::mock();
        let json = s.export_program(AD442).unwrap();
        let v = s.apply(AD42, Op::Import { json }).unwrap();
        assert!(v.device.program.outputs.iter().all(|o| o.fir.is_none()));
        assert_eq!(v.device.program.outputs[2].gain_db, -30.0);
        assert!(v.message.contains("dropped"));
    }

    #[test]
    fn import_reads_files_of_0_1_and_refuses_other_formats() {
        let mut s = Session::mock();
        let json = s.export_program(AD42).unwrap();
        let old = json.replace(FILE_FORMAT, OLD_FILE_FORMAT);
        assert!(s.apply(AD42, Op::Import { json: old }).is_ok());
        let other = json.replace(FILE_FORMAT, "other-program");
        assert!(s.apply(AD42, Op::Import { json: other }).is_err());
    }

    #[test]
    fn static_network_needs_valid_addresses() {
        let mut s = Session::mock();
        let changes = vec![
            Change { pointer: "/settings/network_mode".into(), value: json!("Static") },
            Change { pointer: "/settings/ip".into(), value: json!("300.1.1.1") },
        ];
        assert!(s.apply(AD42, Op::SetMany { changes }).is_err());
    }

    /// Returns an address where nothing listens: commands sent there stay queued.
    fn nowhere() -> String {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.local_addr().unwrap().to_string()
    }

    #[test]
    fn a_live_unit_queues_what_changed_and_holds_back_unverified_frames() {
        let mut s = Session::mock();
        let id = s.connect(&nowhere(), Model::AD42, false).unwrap();
        let v = set(&mut s, &id, "/program/outputs/0/mute", json!(true)).unwrap();
        let link = v.link.unwrap();
        assert_eq!((link.status.pending, link.held, v.message.as_str()), (1, 0, ""));
        assert!(link.held_bands.contains(&"/program/inputs/2/peq/3".to_owned()));
        let v = set(&mut s, &id, "/program/inputs/2/peq/3/kind", json!("Low Shelf")).unwrap();
        assert_eq!(
            v.message,
            "Not sent, never seen in a capture: In 3 EQ 4 type. Allow unverified frames on the Unit page to send them."
        );
        assert_eq!(v.link.unwrap().held, 1);
        let v = set(&mut s, &id, "/program/outputs/0/hpf/enabled", json!(true)).unwrap();
        assert_eq!(v.message, "Kept in the GUI: no command is known for this setting yet.");
        assert!(!v.device.info.online && !v.device.info.synced);
        let v = s.send_all(&id).unwrap();
        assert!(v.message.starts_with("Sending 82 controls to the unit. Not sent, never seen in a capture: In 1 mute, "), "{}", v.message);
        assert!(s.meters(&id, 0.0).is_err());
        assert!(s.apply(&id, Op::Identify).unwrap().message.contains("nothing was sent"));
        assert!(s.set_unverified(&id, true).unwrap().link.unwrap().held_bands.is_empty());
    }

    #[test]
    fn connect_and_disconnect() {
        let mut s = Session::mock();
        let address = nowhere();
        let id = s.connect(&format!(" {address} "), Model::AD442, true).unwrap();
        assert_eq!(id, address);
        assert_eq!(s.connect(&address, Model::AD42, false).unwrap(), id, "already connected");
        assert_eq!(s.summaries().len(), 3);
        assert!(s.disconnect(AD42).is_err(), "mocks stay");
        s.disconnect(&id).unwrap();
        assert_eq!(s.summaries().len(), 2);
        assert!(s.connect("", Model::AD42, false).is_err());
        assert!(s.send_all(AD42).is_err());
    }

    #[test]
    fn ops_parse_from_front_end_json() {
        let op: Op = serde_json::from_value(json!({"op": "reset", "channel": {"bus": "outputs", "index": 1}, "section": "peq"})).unwrap();
        assert!(matches!(op, Op::Reset { section: Section::Peq, .. }));
        let op: Op = serde_json::from_value(json!({"op": "undo"})).unwrap();
        assert!(matches!(op, Op::Undo));
    }
}
