//! Starts the Python engine as a child process and learns its port (ARCHITECTURE.md §3).
//!
//! The shell has no business logic: it generates the session secret, gives it to the engine
//! through an environment variable, reads the `{"event":"ready","port":N}` line the engine
//! prints on stdout, and stops the engine when the window closes.

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;

use serde::{Deserialize, Serialize};

const SECRET_BYTES: usize = 32;

/// What the interface needs to talk to the engine.
#[derive(Clone, Debug, Serialize)]
pub struct EngineInfo {
    pub port: u16,
    pub secret: String,
}

#[derive(Deserialize)]
struct ReadyLine {
    event: String,
    port: u16,
}

#[derive(Default)]
struct Inner {
    child: Option<Child>,
    info: Option<EngineInfo>,
    error: Option<String>,
}

/// Shared state managed by Tauri.
#[derive(Clone, Default)]
pub struct Engine(Arc<Mutex<Inner>>);

/// Random secret, hex encoded.
pub fn new_secret() -> Result<String, String> {
    let mut bytes = [0u8; SECRET_BYTES];
    getrandom::getrandom(&mut bytes).map_err(|e| e.to_string())?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// Parse one stdout line; `Some(port)` for the ready announcement.
pub fn parse_ready(line: &str) -> Option<u16> {
    let ready: ReadyLine = serde_json::from_str(line.trim()).ok()?;
    (ready.event == "ready").then_some(ready.port)
}

/// Where the installer puts the engine (`tauri.bundle.json`), under the app's resources.
const BUNDLED_ENGINE: &str = "engine";

/// Interpreter of the engine bundled by the installer, if this build has one (issue #29).
pub fn bundled_python(resource_dir: &Path) -> Option<PathBuf> {
    let root = resource_dir.join(BUNDLED_ENGINE).join("python");
    let python = if cfg!(windows) {
        root.join("python.exe")
    } else {
        root.join("bin").join("python3")
    };
    python.is_file().then_some(python)
}

/// How to run the engine.
///
/// `OBF_ENGINE` names an engine executable (manual tests). An installed app runs the engine
/// it bundles, with its data in `data_dir`: never in the install folder, which an uninstall
/// may remove. Otherwise, in development, the engine runs from the uv workspace two levels
/// above this crate.
pub fn engine_command(resource_dir: Option<&Path>, data_dir: Option<&Path>) -> Command {
    if let Ok(exe) = std::env::var("OBF_ENGINE") {
        return Command::new(exe);
    }
    if let Some(python) = resource_dir.and_then(bundled_python) {
        let mut cmd = Command::new(python);
        // -I: ignore PYTHON* variables and the user's site-packages, run only what we ship.
        cmd.args(["-I", "-m", "openbikefit.engine"]);
        if let Some(dir) = data_dir {
            cmd.env("OBF_DATA_DIR", dir);
        }
        return cmd;
    }
    let workspace = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let mut cmd = Command::new("uv");
    cmd.current_dir(workspace)
        .args(["run", "python", "-m", "openbikefit.engine"]);
    if std::env::var("OBF_SIMULATED").is_ok_and(|v| v == "1") {
        cmd.arg("--simulated");
    }
    cmd
}

impl Engine {
    /// Spawn the engine; the port is filled in once it announces itself.
    pub fn start(&self, mut cmd: Command) -> Result<(), String> {
        let secret = new_secret()?;
        cmd.env("OBF_SESSION_SECRET", &secret)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = cmd
            .spawn()
            .map_err(|e| format!("cannot start the engine: {e}"))?;
        let stdout = child.stdout.take().ok_or("engine stdout unavailable")?;
        self.lock().child = Some(child);

        let state = self.clone();
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                if let Some(port) = parse_ready(&line) {
                    state.lock().info = Some(EngineInfo {
                        port,
                        secret: secret.clone(),
                    });
                }
            }
            let mut inner = state.lock();
            if inner.info.is_none() {
                inner.error = Some("the engine stopped before announcing its port".into());
            }
        });
        Ok(())
    }

    pub fn info(&self) -> Result<EngineInfo, String> {
        let inner = self.lock();
        match (&inner.info, &inner.error) {
            (Some(info), _) => Ok(info.clone()),
            (None, Some(error)) => Err(error.clone()),
            (None, None) => Err("starting".into()),
        }
    }

    pub fn fail(&self, error: String) {
        self.lock().error = Some(error);
    }

    pub fn stop(&self) {
        if let Some(mut child) = self.lock().child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, Inner> {
        self.0
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_the_ready_line() {
        assert_eq!(
            parse_ready(r#"{"event":"ready","port":51234}"#),
            Some(51234)
        );
        assert_eq!(
            parse_ready("  {\"event\":\"ready\",\"port\":80}\n"),
            Some(80)
        );
        assert_eq!(parse_ready(r#"{"event":"other","port":1}"#), None);
        assert_eq!(parse_ready("INFO starting"), None);
    }

    #[test]
    fn secrets_are_long_and_random() {
        let a = new_secret().unwrap();
        let b = new_secret().unwrap();
        assert_eq!(a.len(), SECRET_BYTES * 2);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(a, b);
    }

    #[test]
    fn reports_starting_then_failure() {
        let engine = Engine::default();
        assert_eq!(engine.info().unwrap_err(), "starting");
        engine.fail("boom".into());
        assert_eq!(engine.info().unwrap_err(), "boom");
    }

    #[test]
    fn finds_the_bundled_engine_only_when_installed() {
        let dir = std::env::temp_dir().join("obf-bundle-test");
        assert_eq!(bundled_python(&dir), None);
        let python = if cfg!(windows) {
            dir.join("engine/python/python.exe")
        } else {
            dir.join("engine/python/bin/python3")
        };
        std::fs::create_dir_all(python.parent().unwrap()).unwrap();
        std::fs::write(&python, b"").unwrap();
        assert_eq!(bundled_python(&dir), Some(python));
        let cmd = engine_command(Some(&dir), Some(Path::new("data")));
        if std::env::var("OBF_ENGINE").is_err() {
            let args: Vec<_> = cmd.get_args().collect();
            assert_eq!(args, ["-I", "-m", "openbikefit.engine"]);
            let data = cmd
                .get_envs()
                .find(|(k, _)| *k == "OBF_DATA_DIR")
                .and_then(|(_, v)| v);
            assert_eq!(data, Some(std::ffi::OsStr::new("data")));
        }
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
