//! The Python backend sidecar: start it on a free port with a fresh token, wait for
//! /api/health, and stop it on quit by closing its stdin (SIMPLD_WATCH_STDIN), which
//! it also sees if this process dies.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{AppHandle, Manager};

#[derive(Default)]
pub struct Backend {
    child: Mutex<Option<Child>>,
}

fn first_free_port(start: u16) -> u16 {
    (start..=u16::MAX)
        .find(|port| TcpListener::bind(("127.0.0.1", *port)).is_ok())
        .unwrap_or(start)
}

fn new_token() -> String {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).expect("no system randomness");
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

/// Whether the backend on `port` answers GET /api/health with 200.
pub fn healthy(port: u16) -> bool {
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&address, Duration::from_secs(1)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(1)));
    let request = "GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n";
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut head = [0u8; 16];
    let read = stream.read(&mut head).unwrap_or(0);
    let status = String::from_utf8_lossy(&head[..read]);
    status.starts_with("HTTP/1.1 200") || status.starts_with("HTTP/1.0 200")
}

/// The packaged backend: resources/backend/simpld-backend, or BACKEND_BIN. A dev build
/// ignores the resources: they hold whatever `npm run dist` last built, not the source.
fn bundled(app: &AppHandle) -> Option<PathBuf> {
    if let Some(bin) = std::env::var_os("BACKEND_BIN") {
        return Some(PathBuf::from(bin));
    }
    if cfg!(debug_assertions) {
        return None;
    }
    let exe = if cfg!(windows) { "simpld-backend.exe" } else { "simpld-backend" };
    let resources = app.path().resource_dir().ok()?;
    Some(resources.join("backend").join(exe)).filter(|path| path.is_file())
}

impl Backend {
    /// Starts the backend and returns its port and token. In dev, a backend already
    /// running on SIMPLD_PORT (`npm run backend`) is used instead.
    pub fn start(&self, app: &AppHandle) -> (u16, String) {
        let asked = std::env::var("SIMPLD_PORT").ok().and_then(|port| port.parse().ok());
        if cfg!(debug_assertions) {
            if let Some(port) = asked.filter(|port| healthy(*port)) {
                return (port, String::new());
            }
        }
        let port = first_free_port(asked.unwrap_or(8000));
        let token = new_token();
        let bin = bundled(app);
        let mut command = match &bin {
            Some(bin) => Command::new(bin),
            None => {
                // Dev: the project's own Python, from the repository root.
                let mut command = Command::new(if cfg!(windows) { "python" } else { "python3" });
                command.args(["-m", "backend.app"]).current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/.."));
                command
            }
        };
        command
            .env("SIMPLD_PORT", port.to_string())
            .env("SIMPLD_WATCH_STDIN", "1")
            .env("SIMPLD_BACKEND_TOKEN", &token)
            .stdin(Stdio::piped());
        if bin.is_some() {
            command.stdout(Stdio::null()).stderr(Stdio::null());
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            command.creation_flags(CREATE_NO_WINDOW);
        }
        match command.spawn() {
            Ok(child) => *self.child.lock().unwrap() = Some(child),
            Err(err) => eprintln!("backend failed to start: {err}"),
        }
        (port, token)
    }

    fn running(&self) -> bool {
        match self.child.lock().unwrap().as_mut() {
            Some(child) => matches!(child.try_wait(), Ok(None)),
            None => false,
        }
    }

    /// Closes the backend's stdin and gives it 8 seconds to shut down, then kills it.
    pub fn stop(&self) {
        let Some(mut child) = self.child.lock().unwrap().take() else { return };
        drop(child.stdin.take());
        let deadline = Instant::now() + Duration::from_secs(8);
        while Instant::now() < deadline {
            if !matches!(child.try_wait(), Ok(None)) {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// Waits for the backend to answer, giving up early if it exits.
pub fn wait_until_healthy(port: u16, backend: &Backend, timeout: Duration) -> bool {
    let start = Instant::now();
    loop {
        if healthy(port) {
            return true;
        }
        if !backend.running() || start.elapsed() > timeout {
            return false;
        }
        std::thread::sleep(Duration::from_millis(300));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tokens_are_fresh_hex() {
        let (a, b) = (new_token(), new_token());
        assert_eq!(a.len(), 64);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(a, b);
    }

    #[test]
    fn skips_a_taken_port() {
        let taken = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = taken.local_addr().unwrap().port();
        assert_ne!(first_free_port(port), port);
    }

    #[test]
    fn nothing_listening_is_not_healthy() {
        let free = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        assert!(!healthy(free));
    }
}
