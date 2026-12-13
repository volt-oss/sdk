#![allow(dead_code)]
use serde_json::{Value, json};
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
    sync::OnceLock,
    time::Duration,
};
use tempfile::TempDir;
use volt_sdk::{Volt, VoltBuilder};

fn binary() -> &'static Path {
    static DIRECTORY: OnceLock<TempDir> = OnceLock::new();
    DIRECTORY
        .get_or_init(|| {
            let dir = tempfile::tempdir().unwrap();
            let path = dir.path().join(if cfg!(windows) {
                "fixture.exe"
            } else {
                "fixture"
            });
            let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/support/fake_cli.rs");
            let output = Command::new(std::env::var_os("RUSTC").unwrap_or_else(|| "rustc".into()))
                .arg("--edition=2024")
                .arg("--crate-name=fake_cli")
                .arg(source)
                .arg("-o")
                .arg(path)
                .output()
                .unwrap();
            assert!(
                output.status.success(),
                "{}",
                String::from_utf8_lossy(&output.stderr)
            );
            dir
        })
        .path()
}

pub struct Cli {
    pub dir: TempDir,
    pub executable: PathBuf,
}
impl Cli {
    pub fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        let source = if cfg!(windows) {
            "fixture.exe"
        } else {
            "fixture"
        };
        let name = format!(
            "f_{}{}",
            dir.path().file_name().unwrap().to_string_lossy(),
            if cfg!(windows) { ".exe" } else { "" }
        );
        let executable = dir.path().join(name);
        // Parallel Unix forks must not inherit writable handles to a new executable.
        #[cfg(unix)]
        fs::hard_link(binary().join(source), &executable).unwrap();
        #[cfg(not(unix))]
        fs::copy(binary().join(source), &executable).unwrap();
        let cli = Self { dir, executable };
        cli.reply(load("status"));
        cli
    }
    pub fn builder(&self) -> VoltBuilder {
        Volt::builder()
            .executable(&self.executable)
            .process_timeout(Duration::from_secs(10))
    }
    pub fn client(&self) -> Volt {
        self.builder().build().unwrap()
    }
    pub fn reply(&self, value: Value) {
        self.raw(&serde_json::to_vec(&value).unwrap(), 0, b"", 0, &[]);
    }
    pub fn raw(
        &self,
        stdout: &[u8],
        exit: u64,
        stderr: &[u8],
        delay: u64,
        steps: &[(u64, &str, Vec<u8>)],
    ) {
        self.configure(
            &self.dir.path().join("response"),
            stdout,
            exit,
            stderr,
            delay,
            steps,
        );
    }
    pub fn sequence(&self, index: usize, value: Value, exit: u64, steps: &[(u64, &str, Vec<u8>)]) {
        self.configure(
            &self.dir.path().join("responses").join(index.to_string()),
            &serde_json::to_vec(&value).unwrap(),
            exit,
            b"",
            0,
            steps,
        );
    }
    fn configure(
        &self,
        dir: &Path,
        stdout: &[u8],
        exit: u64,
        stderr: &[u8],
        delay: u64,
        steps: &[(u64, &str, Vec<u8>)],
    ) {
        fs::create_dir_all(dir).unwrap();
        fs::write(dir.join("stdout"), stdout).unwrap();
        fs::write(dir.join("stderr"), stderr).unwrap();
        fs::write(dir.join("exit"), exit.to_string()).unwrap();
        fs::write(dir.join("delay"), delay.to_string()).unwrap();
        let mut schedule = String::new();
        for (index, (delay, channel, bytes)) in steps.iter().enumerate() {
            fs::write(dir.join(format!("chunk-{index}")), bytes).unwrap();
            schedule.push_str(&format!("{delay}\t{channel}\tchunk-{index}\n"));
        }
        fs::write(dir.join("steps"), schedule).unwrap();
    }
    pub fn record(&self, index: usize) -> PathBuf {
        self.dir.path().join("requests").join(index.to_string())
    }
    pub fn args(&self, index: usize) -> Vec<String> {
        let bytes = fs::read(self.record(index).join("args")).unwrap();
        let mut values = Vec::new();
        let mut slice = bytes.as_slice();
        while !slice.is_empty() {
            let count = u32::from_le_bytes(slice[..4].try_into().unwrap()) as usize;
            values.push(String::from_utf8(slice[4..4 + count].to_vec()).unwrap());
            slice = &slice[4 + count..];
        }
        values
    }
    pub fn command(&self, index: usize) -> Vec<String> {
        let args = self.args(index);
        assert_eq!(&args[..2], &["--json", "--no-input"]);
        args[2..].to_vec()
    }
    pub fn stdin(&self, index: usize) -> Vec<u8> {
        fs::read(self.record(index).join("stdin")).unwrap()
    }
    pub async fn started(&self, index: usize) {
        tokio::time::timeout(Duration::from_secs(10), async {
            while !self.record(index).join("args").exists() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        })
        .await
        .unwrap();
    }
    pub fn count(&self) -> usize {
        fs::read_dir(self.dir.path().join("requests")).map_or(0, |v| v.count())
    }
    pub fn assert_reaped(&self, index: usize) {
        let pid = fs::read_to_string(self.record(index).join("pid")).unwrap();
        #[cfg(windows)]
        {
            let output = Command::new("tasklist")
                .args(["/FI", &format!("PID eq {pid}"), "/NH"])
                .output()
                .unwrap();
            let listing = String::from_utf8_lossy(&output.stdout);
            let image = self.executable.file_name().unwrap().to_string_lossy();
            assert!(
                !(listing.split_whitespace().any(|v| v == pid) && listing.contains(image.as_ref())),
                "owned child is still running: {listing}"
            );
        }
        #[cfg(target_os = "linux")]
        {
            let process = Path::new("/proc").join(&pid);
            let command = fs::read(process.join("cmdline")).unwrap_or_default();
            let reused = !command.is_empty()
                && !String::from_utf8_lossy(&command).contains(self.executable.to_str().unwrap());
            assert!(
                !process.exists() || reused,
                "owned child is still running or unreaped"
            );
        }
        #[cfg(all(unix, not(target_os = "linux")))]
        assert!(
            !Command::new("kill")
                .args(["-0", &pid])
                .stderr(std::process::Stdio::null())
                .status()
                .unwrap()
                .success(),
            "child is still running or unreaped"
        );
    }
}
pub fn load(name: &str) -> Value {
    serde_json::from_str(
        &fs::read_to_string(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("tests/fixtures")
                .join(format!("{name}.json")),
        )
        .unwrap(),
    )
    .unwrap()
}
pub fn success(data: Value) -> Value {
    json!({"schemaVersion":1,"ok":true,"data":data,"error":null})
}
pub fn failure(code: &str, data: Value) -> Value {
    json!({"schemaVersion":1,"ok":false,"data":data,"error":{"code":code,"message":"Public failure"}})
}
pub fn event(kind: &str) -> Vec<u8> {
    let mut bytes = serde_json::to_vec(&success(json!({"type":kind,"timestampMs":1}))).unwrap();
    bytes.push(b'\n');
    bytes
}
pub fn progress(phase: &str, percent: Value) -> Vec<u8> {
    let mut bytes=serde_json::to_vec(&json!({"schemaVersion":1,"type":"installation_progress","id":"operation-1","phase":phase,"progress":{"percent":percent}})).unwrap();
    bytes.push(b'\n');
    bytes
}
