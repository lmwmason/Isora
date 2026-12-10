//! Inventory-only benchmark for ordinary installed wheels in one known directory.
//! Dependency checks and interpreter discovery are outside this workload.

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::io::{self, Write};
use std::path::Path;

fn canonicalize(name: &str) -> String {
    let mut result = String::with_capacity(name.len());
    for c in name.chars() {
        match c {
            '.' | '_' | '-' if !result.ends_with('-') => result.push('-'),
            '.' | '_' | '-' => {}
            _ => result.push(c.to_ascii_lowercase()),
        }
    }
    result
}

fn scan(root: &Path) -> io::Result<BTreeMap<String, String>> {
    let mut inventory = BTreeMap::new();
    for entry in fs::read_dir(root)? {
        let path = entry?.path();
        if path.extension().and_then(|value| value.to_str()) != Some("dist-info") {
            continue;
        }
        let metadata = fs::read_to_string(path.join("METADATA"))?;
        let mut name = None;
        let mut version = None;
        for line in metadata.lines().take_while(|line| !line.is_empty()) {
            if let Some((header, value)) = line.split_once(':') {
                if header.eq_ignore_ascii_case("name") && name.is_none() {
                    name = Some(value.trim_start());
                }
                if header.eq_ignore_ascii_case("version") && version.is_none() {
                    version = Some(value.trim_start());
                }
            }
            if name.is_some() && version.is_some() {
                break;
            }
        }
        let (Some(name), Some(version)) = (name, version) else {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "missing Name or Version",
            ));
        };
        if inventory
            .insert(canonicalize(name), version.to_owned())
            .is_some()
        {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "duplicate distribution",
            ));
        }
    }
    Ok(inventory)
}

fn main() -> io::Result<()> {
    let root = env::args_os().nth(1).ok_or_else(|| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "provide a site-packages directory",
        )
    })?;
    let mut out = io::BufWriter::new(io::stdout().lock());
    for (name, version) in scan(Path::new(&root))? {
        writeln!(out, "{name}=={version}")?;
    }
    out.flush()
}
