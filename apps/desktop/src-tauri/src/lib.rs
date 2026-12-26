//! Tauri shell of OpenBikeFit. All analysis happens in the Python engine (engine/).

mod engine;

use engine::{engine_command, Engine, EngineInfo};
use tauri::{Manager, RunEvent};

/// Port and secret of the engine, once it is ready (polled by the interface).
#[tauri::command]
fn engine_info(state: tauri::State<'_, Engine>) -> Result<EngineInfo, String> {
    state.info()
}

/// Start the engine again after it died.
#[tauri::command]
fn engine_restart(app: tauri::AppHandle, state: tauri::State<'_, Engine>) -> Result<(), String> {
    state.restart(command(&app))
}

fn command(app: &tauri::AppHandle) -> std::process::Command {
    let resources = app.path().resource_dir().ok();
    let data = app.path().app_local_data_dir().ok();
    engine_command(resources.as_deref(), data.as_deref())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let engine = Engine::default();
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(engine.clone())
        .invoke_handler(tauri::generate_handler![engine_info, engine_restart])
        .setup(|app| {
            let engine = app.state::<Engine>();
            if let Err(error) = engine.start(command(app.handle())) {
                engine.fail(error);
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the OpenBikeFit shell");

    app.run(move |_, event| {
        if let RunEvent::Exit = event {
            engine.stop();
        }
    });
}
