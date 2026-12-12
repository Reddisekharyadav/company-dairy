//! WorkSense AI Rust launcher.
//!
//! The product backend remains Python (FastAPI dashboard, trackers, reports,
//! OCR and AI features).  This small Rust executable is the user-facing
//! bundle entry point: it finds or extracts the Python backend executable,
//! starts it once, waits for the local dashboard, and opens the browser.
//!
//! Two bundle layouts are supported:
//!
//! 1. **Embedded** (release direct download): CI sets
//!    `WORKSENSE_EMBED_BACKEND=/path/to/WorkSenseBackend[.exe]` while building
//!    this crate, so the Python backend is compiled into the Rust executable
//!    and extracted to the WorkSense app-data folder on first run.
//! 2. **Sidecar** (zip bundle / local development): the launcher looks for
//!    `backend/WorkSenseBackend[.exe]` beside itself.

use std::env;
use std::ffi::OsString;
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

include!(concat!(env!("OUT_DIR"), "/embedded_backend.rs"));

const VERSION: &str = env!("CARGO_PKG_VERSION");
const DEFAULT_PORTS: [u16; 3] = [8765, 8000, 8080];

#[derive(Debug, Default)]
struct Options {
    check: bool,
    no_browser: bool,
    headless: bool,
    backend: Option<PathBuf>,
    port: Option<u16>,
    passthrough: Vec<OsString>,
}

fn print_help() {
    println!(
        "WorkSense AI launcher {VERSION}\n\n\
         Usage: WorkSense [options] [-- backend-args...]\n\n\
         Options:\n\
           --check             Show backend/dashboard status without starting\n\
           --no-browser        Start WorkSense without opening the dashboard\n\
           --headless          Start without tray/widget/browser (WS_HEADLESS=1)\n\
           --backend <path>    Use a specific Python backend executable\n\
           --port <port>       Probe this dashboard port first\n\
           -h, --help          Show this help\n\
           -V, --version       Show launcher version\n\n\
         Environment:\n\
           WORKSENSE_BACKEND   Path to WorkSenseBackend[.exe]\n\
           WS_HEADLESS=1       Same as --headless\n"
    );
}

fn parse_args<I>(args: I) -> Result<Option<Options>, String>
where
    I: IntoIterator<Item = OsString>,
{
    let mut options = Options::default();
    let mut iter = args.into_iter().peekable();
    while let Some(arg) = iter.next() {
        let text = arg.to_string_lossy();
        match text.as_ref() {
            "-h" | "--help" => {
                print_help();
                return Ok(None);
            }
            "-V" | "--version" => {
                println!("WorkSense launcher {VERSION}");
                return Ok(None);
            }
            "--check" => options.check = true,
            "--no-browser" => options.no_browser = true,
            "--headless" => {
                options.headless = true;
                options.no_browser = true;
            }
            "--open-dashboard" => options.no_browser = false,
            "--backend" => {
                let value = iter
                    .next()
                    .ok_or_else(|| "--backend requires a path".to_string())?;
                options.backend = Some(PathBuf::from(value));
            }
            "--port" => {
                let value = iter
                    .next()
                    .ok_or_else(|| "--port requires a number".to_string())?;
                let port = value
                    .to_string_lossy()
                    .parse::<u16>()
                    .map_err(|_| "--port must be a number between 1 and 65535".to_string())?;
                if port == 0 {
                    return Err("--port must be between 1 and 65535".to_string());
                }
                options.port = Some(port);
            }
            "--" => {
                options.passthrough.extend(iter);
                break;
            }
            _ => options.passthrough.push(arg),
        }
    }
    if env::var("WS_HEADLESS").ok().as_deref() == Some("1") {
        options.headless = true;
        options.no_browser = true;
    }
    Ok(Some(options))
}

fn app_data_dir() -> PathBuf {
    if let Some(appdata) = env::var_os("APPDATA") {
        if !appdata.is_empty() {
            return PathBuf::from(appdata).join("WorkSense");
        }
    }
    let home = env::var_os("HOME")
        .or_else(|| env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    home.join("WorkSense")
}

fn log_line(message: &str) {
    let dir = app_data_dir();
    let _ = fs::create_dir_all(&dir);
    let path = dir.join("launcher.log");
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|duration| duration.as_secs())
            .unwrap_or(0);
        let _ = writeln!(file, "[{secs}] {message}");
    }
}

fn backend_file_names() -> Vec<&'static str> {
    if cfg!(windows) {
        vec![
            "WorkSenseBackend.exe",
            "WorkSense-Python.exe",
            "WorkSenseBackend",
            "WorkSense-Python",
        ]
    } else {
        vec![
            "WorkSenseBackend",
            "WorkSense-Python",
            "WorkSenseBackend.exe",
            "WorkSense-Python.exe",
        ]
    }
}

fn same_path(left: &Path, right: &Path) -> bool {
    match (fs::canonicalize(left), fs::canonicalize(right)) {
        (Ok(a), Ok(b)) => a == b,
        _ => left == right,
    }
}

fn sidecar_candidates(exe_dir: &Path) -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    for name in backend_file_names() {
        candidates.push(exe_dir.join("backend").join(name));
        candidates.push(exe_dir.join(name));
    }
    candidates
}

fn find_sidecar_backend(options: &Options) -> Option<PathBuf> {
    if let Some(path) = &options.backend {
        return Some(path.clone());
    }
    if let Some(path) = env::var_os("WORKSENSE_BACKEND") {
        if !path.is_empty() {
            return Some(PathBuf::from(path));
        }
    }

    let current_exe = env::current_exe().ok();
    let exe_dir = current_exe
        .as_ref()
        .and_then(|path| path.parent().map(Path::to_path_buf))
        .unwrap_or_else(|| PathBuf::from("."));

    for candidate in sidecar_candidates(&exe_dir) {
        if !candidate.is_file() {
            continue;
        }
        if let Some(current) = &current_exe {
            if same_path(&candidate, current) {
                continue;
            }
        }
        return Some(candidate);
    }
    None
}

fn fnv1a64(bytes: &[u8]) -> u64 {
    let mut hash = 0xcbf29ce484222325u64;
    for byte in bytes {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x100000001b3);
    }
    hash
}

fn extracted_backend_path() -> PathBuf {
    let name = if EMBEDDED_BACKEND_NAME.is_empty() {
        if cfg!(windows) {
            "WorkSenseBackend.exe"
        } else {
            "WorkSenseBackend"
        }
    } else {
        EMBEDDED_BACKEND_NAME
    };
    let fingerprint = format!(
        "{:016x}-{}",
        fnv1a64(EMBEDDED_BACKEND),
        EMBEDDED_BACKEND.len()
    );
    app_data_dir()
        .join("backend")
        .join(fingerprint)
        .join(name)
}

fn extract_embedded_backend() -> Result<Option<PathBuf>, String> {
    if EMBEDDED_BACKEND.is_empty() {
        return Ok(None);
    }
    let target = extracted_backend_path();
    let marker = target.with_extension("complete");
    if target.is_file() && marker.is_file() {
        if let Ok(metadata) = fs::metadata(&target) {
            if metadata.len() == EMBEDDED_BACKEND.len() as u64 {
                return Ok(Some(target));
            }
        }
    }

    let parent = target
        .parent()
        .ok_or_else(|| "embedded backend path has no parent".to_string())?;
    fs::create_dir_all(parent)
        .map_err(|error| format!("could not create {}: {error}", parent.display()))?;
    let temp = target.with_extension("tmp");
    fs::write(&temp, EMBEDDED_BACKEND)
        .map_err(|error| format!("could not extract backend to {}: {error}", temp.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&temp, fs::Permissions::from_mode(0o755));
    }
    if target.exists() {
        let _ = fs::remove_file(&target);
    }
    fs::rename(&temp, &target).map_err(|error| {
        format!(
            "could not install extracted backend {}: {error}",
            target.display()
        )
    })?;
    let _ = fs::write(
        &marker,
        format!("{} {}\n", EMBEDDED_BACKEND.len(), fnv1a64(EMBEDDED_BACKEND)),
    );
    log_line(&format!("Extracted embedded Python backend to {}", target.display()));
    Ok(Some(target))
}

fn resolve_backend(options: &Options) -> Result<PathBuf, String> {
    if let Some(path) = find_sidecar_backend(options) {
        if path.is_file() {
            return Ok(path);
        }
        return Err(format!("backend executable not found: {}", path.display()));
    }
    if let Some(path) = extract_embedded_backend()? {
        return Ok(path);
    }
    Err(
        "WorkSense Python backend was not found. Expected backend/WorkSenseBackend[.exe] \
         beside the launcher, WORKSENSE_BACKEND to be set, or an embedded release build."
            .to_string(),
    )
}

fn probe_port(port: u16) -> bool {
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = match TcpStream::connect_timeout(&address, Duration::from_millis(350)) {
        Ok(stream) => stream,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(700)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(700)));
    let request = format!(
        "GET /api/status HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut buffer = [0u8; 2048];
    let read = stream.read(&mut buffer).unwrap_or(0);
    let response = String::from_utf8_lossy(&buffer[..read]);
    response.contains("200") && response.contains("tracking")
}

fn running_dashboard_port(options: &Options) -> Option<u16> {
    let mut ports = Vec::new();
    if let Some(port) = options.port {
        ports.push(port);
    }
    for port in DEFAULT_PORTS {
        if !ports.contains(&port) {
            ports.push(port);
        }
    }
    ports.into_iter().find(|port| probe_port(*port))
}

fn open_dashboard(port: u16) {
    let url = format!("http://127.0.0.1:{port}");
    let result = if cfg!(windows) {
        Command::new("cmd")
            .args(["/C", "start", "", &url])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
    } else if cfg!(target_os = "macos") {
        Command::new("open")
            .arg(&url)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
    } else {
        Command::new("xdg-open")
            .arg(&url)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
    };
    if let Err(error) = result {
        log_line(&format!("Could not open dashboard {url}: {error}"));
        eprintln!("WorkSense is running at {url}");
    }
}

fn spawn_backend(backend: &Path, options: &Options) -> Result<Child, String> {
    let mut command = Command::new(backend);
    command
        .args(&options.passthrough)
        .env("WS_LAUNCHER", "rust")
        .env("WS_BACKEND_EXE", backend)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    if options.headless {
        command.env("WS_HEADLESS", "1");
    }
    if let Some(port) = options.port {
        command.env("WS_DASHBOARD_PORT", port.to_string());
    }

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x00000200;
        const DETACHED_PROCESS: u32 = 0x00000008;
        command.creation_flags(CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS);
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }

    command
        .spawn()
        .map_err(|error| format!("could not start backend {}: {error}", backend.display()))
}

fn wait_for_dashboard(options: &Options, child: &mut Child) -> Result<u16, String> {
    let deadline = Instant::now() + Duration::from_secs(25);
    loop {
        if let Some(port) = running_dashboard_port(options) {
            return Ok(port);
        }
        if let Ok(Some(status)) = child.try_wait() {
            return Err(format!(
                "WorkSense backend exited before the dashboard was ready ({status}). \
                 Check {}",
                app_data_dir().join("worksense.log").display()
            ));
        }
        if Instant::now() >= deadline {
            return Err(format!(
                "WorkSense backend started but the dashboard did not answer within 25s. \
                 Check {}",
                app_data_dir().join("worksense.log").display()
            ));
        }
        std::thread::sleep(Duration::from_millis(350));
    }
}

fn run(options: Options) -> Result<(), String> {
    let backend = resolve_backend(&options)?;
    let running_port = running_dashboard_port(&options);

    if options.check {
        println!("WorkSense launcher {VERSION}");
        println!("Backend: {}", backend.display());
        println!(
            "Embedded backend: {}",
            if EMBEDDED_BACKEND.is_empty() {
                "no (sidecar layout)".to_string()
            } else {
                format!("yes ({} bytes)", EMBEDDED_BACKEND.len())
            }
        );
        match running_port {
            Some(port) => println!("Dashboard: running at http://127.0.0.1:{port}"),
            None => println!("Dashboard: not running"),
        }
        println!("Log: {}", app_data_dir().join("launcher.log").display());
        return Ok(());
    }

    if let Some(port) = running_port {
        log_line(&format!("WorkSense already running on port {port}"));
        if !options.no_browser {
            open_dashboard(port);
        } else {
            println!("WorkSense is already running at http://127.0.0.1:{port}");
        }
        return Ok(());
    }

    log_line(&format!("Starting Python backend {}", backend.display()));
    let mut child = spawn_backend(&backend, &options)?;
    let port = wait_for_dashboard(&options, &mut child)?;
    log_line(&format!("WorkSense dashboard ready on port {port}"));
    if !options.no_browser {
        open_dashboard(port);
    } else {
        println!("WorkSense is running at http://127.0.0.1:{port}");
    }
    Ok(())
}

fn main() {
    let options = match parse_args(env::args_os().skip(1)) {
        Ok(Some(options)) => options,
        Ok(None) => return,
        Err(error) => {
            eprintln!("{error}");
            std::process::exit(2);
        }
    };
    if let Err(error) = run(options) {
        log_line(&format!("Launcher error: {error}"));
        eprintln!("WorkSense launcher error: {error}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fnv_hash_is_stable() {
        assert_eq!(fnv1a64(b""), 0xcbf29ce484222325);
        assert_ne!(fnv1a64(b"worksense"), fnv1a64(b"WorkSense"));
    }

    #[test]
    fn sidecar_candidates_prefer_backend_folder() {
        let candidates = sidecar_candidates(Path::new("/opt/worksense"));
        assert!(candidates[0].ends_with("backend/WorkSenseBackend.exe")
            || candidates[0].ends_with("backend/WorkSenseBackend"));
    }

    #[test]
    fn parse_options_and_passthrough() {
        let options = parse_args([
            OsString::from("--headless"),
            OsString::from("--port"),
            OsString::from("8765"),
            OsString::from("--"),
            OsString::from("scan"),
            OsString::from("workspace"),
        ])
        .unwrap()
        .unwrap();
        assert!(options.headless);
        assert!(options.no_browser);
        assert_eq!(options.port, Some(8765));
        assert_eq!(options.passthrough.len(), 2);
    }
}
