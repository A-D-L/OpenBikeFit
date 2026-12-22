//! Tauri shell of OpenBikeFit. All analysis happens in the Python engine (engine/).

mod engine;

use engine::{engine_command, Engine, EngineInfo};
use tauri::{Manager, RunEvent};

/// Port and secret of the engine, once it is ready (polled by the interface).
#[tauri::command]
fn engine_info(state: tauri::State<'_, Engine>) -> Result<EngineInfo, String> {
    state.info()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let engine = Engine::default();
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(engine.clone())
        .invoke_handler(tauri::generate_handler![engine_info])
        .setup(|app| {
            let engine = app.state::<Engine>();
            let resources = app.path().resource_dir().ok();
            let data = app.path().app_local_data_dir().ok();
            let command = engine_command(resources.as_deref(), data.as_deref());
            if let Err(error) = engine.start(command) {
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
