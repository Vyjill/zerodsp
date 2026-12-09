//! Tauri's build step, and a check that a release binary carries the license notices.

use std::env;
use std::path::Path;

/// Notices of the Licenses tab. `make licenses` generates them; Tauri embeds them with the rest of `ui/`.
const LICENSES: &str = "../ui/licenses.html";

fn main() {
    println!("cargo::rerun-if-changed={LICENSES}");
    let present = Path::new(LICENSES).exists();
    if env::var("PROFILE").as_deref() == Ok("release") && !present {
        panic!("ui/licenses.html is missing, and a release binary must carry the license notices: run `make -C gui licenses`");
    }
    tauri_build::build()
}
