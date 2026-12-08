//! Tauri shell: exposes [`admark_core::session::Session`] to the web front end.
//! No protocol yet: every command acts on the mock session.

// Prevents an extra console window on Windows release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{sync::Mutex, time::Instant};

use admark_core::{
    catalog::{self, Catalog},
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

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState { session: Mutex::new(Session::mock()), started: Instant::now() })
        .invoke_handler(tauri::generate_handler![catalog, devices, view, apply, meters, export_program, save_text_file, read_text_file])
        .run(tauri::generate_context!())
        .expect("failed to start the ADMARK mock GUI");
}
