//! Native fixture compiled by test support. Only uses its adjacent scenario files.
use std::{
    fs,
    io::{Read, Write},
    path::Path,
    thread,
    time::Duration,
};

fn read(path: impl AsRef<Path>) -> Vec<u8> {
    fs::read(path).unwrap_or_default()
}
fn number(path: impl AsRef<Path>) -> u64 {
    String::from_utf8_lossy(&read(path))
        .trim()
        .parse()
        .unwrap_or(0)
}

fn main() {
    let executable = std::env::current_exe().unwrap();
    let root = executable.parent().unwrap();
    let requests = root.join("requests");
    fs::create_dir_all(&requests).unwrap();
    let (index, record) = (0..)
        .find_map(|index| {
            let path = requests.join(index.to_string());
            match fs::create_dir(&path) {
                Ok(()) => Some((index, path)),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => None,
                Err(error) => panic!("{error}"),
            }
        })
        .unwrap();
    let sequence = root.join("responses").join(index.to_string());
    let response = if sequence.is_dir() {
        sequence
    } else {
        root.join("response")
    };
    let stdout = read(response.join("stdout"));
    let stderr = read(response.join("stderr"));
    let delay = number(response.join("delay"));
    let code = number(response.join("exit"));
    let steps: Vec<_> = String::from_utf8_lossy(&read(response.join("steps")))
        .lines()
        .map(|line| {
            let mut fields = line.split('\t');
            let delay = fields.next().unwrap().parse::<u64>().unwrap();
            let channel = fields.next().unwrap().to_string();
            let bytes = read(response.join(fields.next().unwrap()));
            (delay, channel, bytes)
        })
        .collect();
    let mut stdin = Vec::new();
    std::io::stdin().read_to_end(&mut stdin).unwrap();
    let mut args = Vec::new();
    for value in std::env::args().skip(1) {
        args.extend_from_slice(&(value.len() as u32).to_le_bytes());
        args.extend_from_slice(value.as_bytes());
    }
    fs::write(record.join("stdin"), stdin).unwrap();
    fs::write(record.join("pid"), std::process::id().to_string()).unwrap();
    fs::write(
        record.join("cwd"),
        std::env::current_dir()
            .unwrap()
            .to_string_lossy()
            .as_bytes(),
    )
    .unwrap();
    fs::write(record.join("args"), args).unwrap();
    std::io::stderr().write_all(&stderr).unwrap();
    std::io::stderr().flush().unwrap();
    thread::sleep(Duration::from_millis(delay));
    for (delay, channel, bytes) in steps {
        thread::sleep(Duration::from_millis(delay));
        let mut writer: Box<dyn Write> = if channel == "stdout" {
            Box::new(std::io::stdout())
        } else {
            Box::new(std::io::stderr())
        };
        if writer
            .write_all(&bytes)
            .and_then(|_| writer.flush())
            .is_err()
        {
            return;
        }
    }
    let _ = std::io::stdout().write_all(&stdout);
    let _ = std::io::stdout().flush();
    std::process::exit(code as i32);
}
