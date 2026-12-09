//! Passive executable validation and platform-specific PATH discovery.
use crate::{ErrorKind, Result, VoltError};
use std::{
    collections::BTreeMap,
    ffi::{OsStr, OsString},
    path::{Path, PathBuf},
};

pub(crate) fn validate(requested: &Path) -> Result<()> {
    if requested.as_os_str().is_empty() || requested.to_string_lossy().contains('\0') {
        return Err(VoltError::invalid(
            "Executable must be a nonempty path or command name",
        ));
    }
    Ok(())
}

pub(crate) fn resolve(
    requested: &Path,
    environment: &BTreeMap<OsString, OsString>,
) -> Result<PathBuf> {
    validate(requested)?;
    #[cfg(windows)]
    if requested
        .extension()
        .is_some_and(|v| v.eq_ignore_ascii_case("bat") || v.eq_ignore_ascii_case("cmd"))
    {
        return Err(VoltError::new(
            ErrorKind::CliExecution,
            "INVALID_EXECUTABLE",
            "Use the Volt executable directly rather than a batch script",
        ));
    }
    let candidates = if requested.is_absolute() || requested.components().count() > 1 {
        vec![requested.to_path_buf()]
    } else {
        let path = environment
            .get(OsStr::new("PATH"))
            .cloned()
            .or_else(|| std::env::var_os("PATH"))
            .unwrap_or_default();
        std::env::split_paths(&path)
            .map(|directory| directory.join(requested))
            .collect()
    };
    for candidate in candidates {
        #[cfg(windows)]
        let candidate = if candidate.extension().is_none() {
            candidate.with_extension("exe")
        } else {
            candidate
        };
        if candidate.is_file() {
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                if candidate
                    .metadata()
                    .map_or(true, |v| v.permissions().mode() & 0o111 == 0)
                {
                    continue;
                }
            }
            return candidate.canonicalize().map_err(VoltError::io);
        }
    }
    Err(VoltError::new(
        ErrorKind::CliNotFound,
        "CLI_NOT_FOUND",
        "Volt CLI was not found. Install the Volt desktop package, open a new terminal, or set the executable path",
    ))
}
