//! Tauri shell: exposes [`zerodsp_core::session::Session`] to the web front end.
//! Two mock units are always there. `connect` adds a live unit; `ZERODSP_HOST` connects one at start-up.

// Prevents an extra console window on Windows release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{sync::Mutex, time::Instant};

use zerodsp_core::{
    catalog::{self, Catalog},
    model::Model,
    session::{Op, Session, Summary, View},
    sim::Meters,
};
use tauri::State;

struct AppState {
    session: Mutex<Session>,
    started: Instant,
}

type Reply<T> = Result<T, String>;

/// Runs `f` on the locked session.
fn with<T>(state: &AppState, f: impl FnOnce(&mut Session) -> Reply<T>) -> Reply<T> {
    let mut session = state.session.lock().map_err(|_| "the session lock is poisoned".to_owned())?;
    f(&mut session)
}

#[tauri::command]
fn catalog() -> Catalog {
    catalog::catalog()
}

#[tauri::command]
fn devices(state: State<'_, AppState>) -> Reply<Vec<Summary>> {
    with(&state, |s| Ok(s.summaries()))
}

#[tauri::command]
fn view(state: State<'_, AppState>, id: String) -> Reply<View> {
    with(&state, |s| s.view(&id))
}

#[tauri::command]
fn apply(state: State<'_, AppState>, id: String, op: Op) -> Reply<View> {
    with(&state, |s| s.apply(&id, op))
}

#[tauri::command]
fn meters(state: State<'_, AppState>, id: String) -> Reply<Meters> {
    let t = state.started.elapsed().as_secs_f64();
    with(&state, |s| s.meters(&id, t))
}

/// Adds the live unit at `address`. Returns its id. See [`Session::connect`].
#[tauri::command]
fn connect(state: State<'_, AppState>, address: String, model: Model, unverified: bool) -> Reply<String> {
    with(&state, |s| s.connect(&address, model, unverified))
}

#[tauri::command]
fn disconnect(state: State<'_, AppState>, id: String) -> Reply<()> {
    with(&state, |s| s.disconnect(&id))
}

#[tauri::command]
fn send_all(state: State<'_, AppState>, id: String) -> Reply<View> {
    with(&state, |s| s.send_all(&id))
}

#[tauri::command]
fn set_unverified(state: State<'_, AppState>, id: String, on: bool) -> Reply<View> {
    with(&state, |s| s.set_unverified(&id, on))
}

#[tauri::command]
fn export_program(state: State<'_, AppState>, id: String) -> Reply<String> {
    with(&state, |s| s.export_program(&id))
}

/// Writes `contents` to `path`, a path the user picked in the save dialog.
/// The page may name any path: acceptable only because it serves local files, never remote content.
#[tauri::command]
fn save_text_file(path: String, contents: String) -> Reply<()> {
    std::fs::write(&path, contents).map_err(|e| format!("{path}: {e}"))
}

/// Returns the contents of `path`, a file the user picked in the open dialog. Same caveat as `save_text_file`.
#[tauri::command]
fn read_text_file(path: String) -> Reply<String> {
    std::fs::read_to_string(&path).map_err(|e| format!("{path}: {e}"))
}

/// Returns the session at start-up: the mock units, and the live unit `ZERODSP_HOST` names, if set.
/// `ZERODSP_MODEL` (AD42 or AD442) gives its model; AD42 if unset. `ZERODSP_UNVERIFIED=1` also sends
/// frames never seen in a capture; otherwise they are held back.
fn session() -> Session {
    let mut session = Session::mock();
    if let Ok(host) = std::env::var("ZERODSP_HOST") {
        let model = match std::env::var("ZERODSP_MODEL").as_deref() {
            Ok("AD442" | "ad442") => Model::AD442,
            _ => Model::AD42,
        };
        let unverified = std::env::var("ZERODSP_UNVERIFIED").as_deref() == Ok("1");
        if let Err(e) = session.connect(&host, model, unverified) {
            eprintln!("zerodsp-gui: ZERODSP_HOST: {e}");
        }
    }
    session
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState { session: Mutex::new(session()), started: Instant::now() })
        .invoke_handler(tauri::generate_handler![
            catalog,
            devices,
            view,
            apply,
            meters,
            connect,
            disconnect,
            send_all,
            set_unverified,
            export_program,
            save_text_file,
            read_text_file
        ])
        .run(tauri::generate_context!())
        .expect("failed to start ZeroDSP");
}
