//! Simpld's desktop shell: one window plus the Python backend as a sidecar.
//!
//! Dev (`npm run dev`): Vite on http://localhost:5173, backend from `python -m backend.app`.
//! Packaged: the PyInstaller backend from the app's resources (`backend/`), the
//! frontend from frontend/dist, built into the binary.
//!
//! The page reaches the backend over HTTP. Its port and token arrive in
//! `window.__SIMPLD__`, set by an initialization script before any page script
//! runs, and the few desktop-only features (folder dialog, open a file, theme,
//! keep awake) are the commands below (frontend/src/native.js).

mod backend;

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{AppHandle, Manager, RunEvent, Theme, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

/// The folder the last folder dialog picked from, so the next one starts there.
#[derive(Default)]
struct LastFolder(Mutex<Option<PathBuf>>);

/// While set, the computer doesn't go to sleep (the app menu's switch).
#[derive(Default)]
struct Awake(Mutex<Option<keepawake::KeepAwake>>);

#[tauri::command]
async fn open_folder(app: AppHandle, last: tauri::State<'_, LastFolder>) -> Result<Option<String>, String> {
    let start = last.0.lock().unwrap().clone();
    let mut dialog = app.dialog().file();
    if let Some(parent) = start {
        dialog = dialog.set_directory(parent);
    }
    if let Some(window) = app.get_webview_window("main") {
        dialog = dialog.set_parent(&window);
    }
    let Some(picked) = dialog.blocking_pick_folder() else { return Ok(None) };
    let picked = picked.into_path().map_err(|err| err.to_string())?;
    *last.0.lock().unwrap() = picked.parent().map(Path::to_path_buf);
    Ok(Some(picked.to_string_lossy().into_owned()))
}

/// Settings → Models → Add a model: picks a GGUF file.
#[tauri::command]
async fn open_model_file(app: AppHandle) -> Result<Option<String>, String> {
    let mut dialog = app.dialog().file().add_filter("GGUF models", &["gguf"]);
    if let Some(window) = app.get_webview_window("main") {
        dialog = dialog.set_parent(&window);
    }
    let Some(picked) = dialog.blocking_pick_file() else { return Ok(None) };
    let picked = picked.into_path().map_err(|err| err.to_string())?;
    Ok(Some(picked.to_string_lossy().into_owned()))
}

/// Opens a file in its default app. Returns an error message, or "" when it opened.
#[tauri::command]
fn open_path(app: AppHandle, target: String) -> String {
    if !Path::new(&target).is_absolute() {
        return "Invalid path.".into();
    }
    match app.opener().open_path(&target, None::<&str>) {
        Ok(()) => String::new(),
        Err(err) => err.to_string(),
    }
}

/// Shows a file in the system file manager.
#[tauri::command]
fn reveal_path(app: AppHandle, target: String) {
    if Path::new(&target).is_absolute() {
        let _ = app.opener().reveal_item_in_dir(&target);
    }
}

/// Opens a web page in the person's own browser.
#[tauri::command]
fn open_url(app: AppHandle, url: String) -> Result<(), String> {
    let parsed = Url::parse(&url).map_err(|err| err.to_string())?;
    if !matches!(parsed.scheme(), "http" | "https") {
        return Err("Only web links can be opened.".into());
    }
    app.opener().open_url(parsed.as_str(), None::<&str>).map_err(|err| err.to_string())
}

/// Settings → Theme: "light", "dark", or anything else to follow the system.
#[tauri::command]
fn set_theme(window: WebviewWindow, theme: String) {
    let _ = window.set_theme(match theme.as_str() {
        "light" => Some(Theme::Light),
        "dark" => Some(Theme::Dark),
        _ => None,
    });
}

fn awake_file(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join("keep-awake.json"))
}

fn keep_awake(awake: &Awake, on: bool) -> bool {
    let mut held = awake.0.lock().unwrap();
    if on && held.is_none() {
        // Like Electron's prevent-app-suspension: no idle sleep; the screen may still turn off.
        *held = keepawake::Builder::default()
            .idle(true)
            .reason("Simpld is open")
            .app_name("Simpld")
            .app_reverse_domain("com.simpld.desktop")
            .create()
            .ok();
    } else if !on {
        *held = None;
    }
    held.is_some()
}

#[tauri::command]
fn get_keep_awake(awake: tauri::State<'_, Awake>) -> bool {
    awake.0.lock().unwrap().is_some()
}

#[tauri::command]
fn set_keep_awake(app: AppHandle, awake: tauri::State<'_, Awake>, on: bool) -> bool {
    let now = keep_awake(&awake, on);
    if let Some(file) = awake_file(&app) {
        let _ = std::fs::create_dir_all(file.parent().unwrap());
        let _ = std::fs::write(file, serde_json::json!({ "on": now }).to_string());
    }
    now
}

fn platform() -> &'static str {
    if cfg!(target_os = "windows") {
        "win32"
    } else if cfg!(target_os = "macos") {
        "darwin"
    } else {
        "linux"
    }
}

/// The app's own pages: the bundled frontend, or Vite in dev.
fn is_app_page(url: &Url) -> bool {
    match (url.scheme(), url.host_str()) {
        ("tauri", _) | ("asset", _) => true,
        ("http" | "https", Some("tauri.localhost")) => true,
        ("http", Some("localhost" | "127.0.0.1")) => cfg!(debug_assertions) && url.port() == Some(5173),
        _ => false,
    }
}

fn create_window(app: &AppHandle, port: u16, token: &str) -> tauri::Result<()> {
    let boot = serde_json::json!({ "backendPort": port, "backendToken": token, "platform": platform() });
    let handle = app.clone();
    let builder = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
        .title("Simpld")
        .inner_size(1280.0, 800.0)
        // Below this the top bar runs out of room for its menu and chat folder.
        .min_inner_size(760.0, 520.0)
        .zoom_hotkeys_enabled(true)
        // Windows only. ElasticOverscroll is the stretch when a touchpad or finger scrolls
        // past an end. The rest are wry's defaults, which setting this replaces.
        .additional_browser_args(
            "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection,ElasticOverscroll \
             --autoplay-policy=no-user-gesture-required",
        )
        // No system title bar: the page draws its own, with each OS's window
        // buttons from tauri-controls (frontend/src/components/TitleControls.jsx).
        .decorations(false)
        .initialization_script(&format!("window.__SIMPLD__ = Object.freeze({boot});"))
        // The window only ever shows the app: a web link opens in the person's browser.
        .on_navigation(move |url| {
            if is_app_page(url) {
                return true;
            }
            if matches!(url.scheme(), "http" | "https") {
                let _ = handle.opener().open_url(url.as_str(), None::<&str>);
            }
            false
        });
    builder.build()?;
    Ok(())
}

pub fn run() {
    let app = tauri::Builder::default()
        // First, so a second launch focuses this window before anything else starts.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(LastFolder::default())
        .manage(Awake::default())
        .manage(backend::Backend::default())
        .invoke_handler(tauri::generate_handler![
            open_folder,
            open_model_file,
            open_path,
            reveal_path,
            open_url,
            set_theme,
            get_keep_awake,
            set_keep_awake
        ])
        .setup(|app| {
            let handle = app.handle().clone();
            let saved = awake_file(&handle)
                .and_then(|file| std::fs::read_to_string(file).ok())
                .and_then(|text| serde_json::from_str::<serde_json::Value>(&text).ok());
            if saved.and_then(|value| value["on"].as_bool()) == Some(true) {
                keep_awake(&handle.state::<Awake>(), true);
            }
            // Start the backend off the main thread, then open the window once it answers.
            std::thread::spawn(move || {
                let state = handle.state::<backend::Backend>();
                let (port, token) = state.start(&handle);
                if !backend::wait_until_healthy(port, &state, Duration::from_secs(45)) {
                    eprintln!("backend did not become healthy in time");
                }
                if let Err(err) = create_window(&handle, port, &token) {
                    eprintln!("could not open the window: {err}");
                    handle.exit(1);
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Simpld");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            handle.state::<backend::Backend>().stop();
        }
    });
}
