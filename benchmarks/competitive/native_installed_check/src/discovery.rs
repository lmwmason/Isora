//! Discover the context for isolated, unmodified Linux CPython venvs.

use crate::Result;
use pep508_rs::{MarkerEnvironment, MarkerEnvironmentBuilder};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::{env, fs};

fn simple_project(directory: &Path) -> Result<()> {
    let text = fs::read_to_string(directory.join("pyproject.toml"))?;
    let document = text.parse::<toml::Table>()?;
    let project = document
        .get("project")
        .and_then(toml::Value::as_table)
        .ok_or("missing project table")?;
    if document.len() != 1
        || !project.iter().all(|(key, value)| match key.as_str() {
            "name" | "version" | "description" | "requires-python" => value.is_str(),
            "dependencies" => value.as_array().is_some_and(Vec::is_empty),
            _ => false,
        })
    {
        return Err("project requires the Python configuration reader".into());
    }
    for name in ["requirements.txt", "uv.lock", "poetry.lock"] {
        if directory.join(name).try_exists()? {
            return Err("project has additional manifests".into());
        }
    }
    Ok(())
}

fn isolated_path(path: &Path, project: bool) -> Result<()> {
    for entry in fs::read_dir(path)? {
        let entry = entry?;
        let path = entry.path();
        let name = entry.file_name();
        let name = name.to_string_lossy();
        if matches!(
            name.as_ref(),
            "sitecustomize.py" | "sitecustomize" | "usercustomize.py"
        ) || path.extension().is_some_and(|ext| {
            ext == "pth"
                || ext == "egg-link"
                || (project && (ext == "dist-info" || ext == "egg-info"))
        }) {
            return Err("custom interpreter search path".into());
        }
    }
    Ok(())
}

pub(crate) fn discover(python: &Path) -> Result<(PathBuf, MarkerEnvironment)> {
    if !cfg!(all(target_os = "linux", target_arch = "x86_64"))
        || !python.is_absolute()
        || env::vars_os()
            .any(|(key, value)| key.to_string_lossy().starts_with("PYTHON") && !value.is_empty())
    {
        return Err("unsupported interpreter environment".into());
    }
    let project = env::current_dir()?;
    simple_project(&project)?;
    isolated_path(&project, true)?;
    let bin = python
        .parent()
        .filter(|path| path.file_name().is_some_and(|name| name == "bin"))
        .ok_or("expected a venv executable")?;
    let venv = bin.parent().ok_or("missing venv directory")?;
    let cfg = fs::read_to_string(venv.join("pyvenv.cfg"))?;
    let fields: HashMap<_, _> = cfg
        .lines()
        .filter_map(|line| line.split_once('='))
        .map(|(key, value)| (key.trim(), value.trim()))
        .collect();
    if fields.get("include-system-site-packages") != Some(&"false") {
        return Err("venv includes system packages".into());
    }
    let version = *fields.get("version").ok_or("missing full venv version")?;
    let mut parts = version.split('.');
    if !matches!(
        (parts.next(), parts.next(), parts.next(), parts.next()),
        (Some("3"), Some(minor), Some(patch), None)
            if !minor.is_empty() && minor.bytes().all(|byte| byte.is_ascii_digit())
                && !patch.is_empty() && patch.bytes().all(|byte| byte.is_ascii_digit())
    ) {
        return Err("unsupported CPython version".into());
    }
    let (short, _) = version
        .rsplit_once('.')
        .ok_or("missing Python patch version")?;
    let executable = python.canonicalize()?;
    let executable_root = executable
        .parent()
        .and_then(Path::parent)
        .and_then(Path::file_name);
    // Require the linked managed interpreter's version to agree with pyvenv.cfg.
    if executable_root.and_then(|name| name.to_str())
        != Some(format!("cpython-{version}-linux-x86_64-gnu").as_str())
        || fields.get("executable").map(Path::new) != Some(executable.as_path())
    {
        return Err("unrecognized interpreter installation".into());
    }
    let site = venv
        .join("lib")
        .join(format!("python{short}"))
        .join("site-packages");
    isolated_path(&site, false)?;
    let release = fs::read_to_string("/proc/sys/kernel/osrelease")?;
    let kernel = fs::read_to_string("/proc/sys/kernel/version")?;
    let environment = MarkerEnvironment::try_from(MarkerEnvironmentBuilder {
        implementation_name: "cpython",
        implementation_version: version,
        os_name: "posix",
        platform_machine: "x86_64",
        platform_python_implementation: "CPython",
        platform_release: release.trim_end(),
        platform_system: "Linux",
        platform_version: kernel.trim_end(),
        python_full_version: version,
        python_version: short,
        sys_platform: "linux",
    })?;
    Ok((site, environment))
}
