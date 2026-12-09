//! Prints the mock session as JSON for the browser preview of the GUI:
//!
//! ```sh
//! cargo run -p zerodsp-core --example dump_mock > ui/mock/session.json
//! ```

use zerodsp_core::{catalog, session::Session};
use serde_json::{json, Map, Value};

fn main() -> Result<(), String> {
    let session = Session::mock();
    let mut views = Map::new();
    for unit in session.summaries() {
        let view = serde_json::to_value(session.view(&unit.id)?).map_err(|e| e.to_string())?;
        views.insert(unit.id, view);
    }
    let dump = json!({
        "catalog": catalog::catalog(),
        "devices": session.summaries(),
        "views": Value::Object(views),
    });
    println!("{}", serde_json::to_string_pretty(&dump).map_err(|e| e.to_string())?);
    Ok(())
}
