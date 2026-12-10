//! Read ordinary universal wheels and print their validated metadata as JSON.
//!
//! Any wheel outside the supported shape makes the whole scan fail, and the
//! Python caller then repeats the scan with its general reader.

use rayon::prelude::*;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::error::Error;
use std::fs;
use std::io::{Cursor, Read};
use std::os::unix::fs::MetadataExt;
use std::path::PathBuf;
use std::process::ExitCode;

type Result<T> = std::result::Result<T, Box<dyn Error + Send + Sync>>;

const MAX_METADATA: u64 = 256 * 1024;
const MAX_WHEEL: u64 = 1024 * 1024;

fn fail<T>(message: &str) -> Result<T> {
    Err(message.into())
}

/// Folded RFC 822 headers up to the first blank line, keyed by lowercase name.
fn headers(contents: &[u8]) -> Result<HashMap<String, Vec<String>>> {
    let mut fields: HashMap<String, Vec<String>> = HashMap::new();
    let mut name = String::new();
    for line in contents.split(|b| *b == b'\n') {
        let line = line.strip_suffix(b"\r").unwrap_or(line);
        if line.contains(&b'\r') {
            return fail("bare carriage return in metadata");
        }
        if line.is_empty() {
            break;
        }
        let text = std::str::from_utf8(line)?;
        if text.starts_with([' ', '\t']) {
            let Some(last) = fields.get_mut(&name).and_then(|values| values.last_mut()) else {
                return fail("unexpected metadata continuation");
            };
            last.push(' ');
            last.push_str(text.trim_start());
            continue;
        }
        let Some((key, value)) = text.split_once(':') else {
            return fail("invalid metadata header");
        };
        if key.is_empty() {
            return fail("invalid metadata header");
        }
        name = key.to_ascii_lowercase();
        fields.entry(name.clone()).or_default().push(value.trim_start().to_owned());
    }
    Ok(fields)
}

fn single<'a>(fields: &'a HashMap<String, Vec<String>>, key: &str) -> Result<Option<&'a str>> {
    match fields.get(key).map(Vec::as_slice) {
        None | Some([]) => Ok(None),
        Some([value]) => Ok(Some(value)),
        Some(_) => fail("duplicate metadata field"),
    }
}

fn member(archive: &mut zip::ZipArchive<Cursor<&[u8]>>, name: &str) -> Result<Vec<u8>> {
    let mut file = archive.by_name(name)?;
    if file.size() > MAX_METADATA {
        return fail("metadata member too large");
    }
    let mut payload = Vec::with_capacity(file.size() as usize);
    file.read_to_end(&mut payload)?; // the zip reader verifies the CRC at end of stream
    Ok(payload)
}

fn scan(path: &PathBuf) -> Result<Value> {
    let filename = path.file_name().and_then(|n| n.to_str()).ok_or("invalid filename")?;
    let stem = filename.strip_suffix("-py3-none-any.whl").ok_or("unsupported wheel tag")?;
    let (dist, release) = stem.split_once('-').ok_or("invalid wheel filename")?;
    let name_ok = !dist.is_empty()
        && dist.split('_').all(|part| {
            !part.is_empty() && part.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        });
    let release_ok = release.split('.').all(|part| {
        !part.is_empty() && part.len() < 10 && part.bytes().all(|b| b.is_ascii_digit())
    });
    if !name_ok || !release_ok {
        return fail("unusual wheel filename");
    }

    let before = fs::metadata(path)?;
    if before.len() > MAX_WHEEL {
        return fail("wheel too large for the native scan");
    }
    let contents = fs::read(path)?;
    if contents.len() as u64 != before.len() {
        return fail("wheel changed while being read");
    }
    let mut archive = zip::ZipArchive::new(Cursor::new(contents.as_slice()))?;
    let mut dist_info = None;
    for name in archive.file_names() {
        let name = name?;
        if let Some(prefix) = name.strip_suffix(".dist-info/METADATA") {
            if prefix.contains('/') || dist_info.replace(prefix.to_owned()).is_some() {
                return fail("expected one top-level METADATA file");
            }
        }
    }
    let dist_info = format!("{}.dist-info", dist_info.ok_or("missing METADATA")?);
    archive.by_name(&format!("{dist_info}/RECORD"))?;
    let metadata = headers(&member(&mut archive, &format!("{dist_info}/METADATA"))?)?;
    let layout = headers(&member(&mut archive, &format!("{dist_info}/WHEEL"))?)?;

    let major = single(&layout, "wheel-version")?.unwrap_or("").split('.').next().unwrap_or("");
    let pure = single(&layout, "root-is-purelib")?.unwrap_or("").to_ascii_lowercase();
    let tags = layout.get("tag").map(Vec::as_slice).unwrap_or(&[]);
    if major != "1" || pure != "true" || tags != ["py3-none-any"] {
        return fail("unsupported WHEEL metadata");
    }
    let version = single(&metadata, "version")?.unwrap_or("");
    let raw_name = single(&metadata, "name")?.unwrap_or("");
    let normalized = raw_name.to_ascii_lowercase().replace(['_', '.'], "-");
    if version != release || (raw_name != dist.replace('_', "-") && normalized != dist.replace('_', "-")) {
        return fail("filename and metadata need the general reader");
    }

    let after = fs::metadata(path)?;
    if (before.size(), before.mtime_nsec(), before.mtime(), before.ctime(), before.ctime_nsec())
        != (after.size(), after.mtime_nsec(), after.mtime(), after.ctime(), after.ctime_nsec())
    {
        return fail("wheel changed while being read");
    }
    let empty = Vec::new();
    Ok(json!([
        filename,
        version,
        metadata.get("requires-dist").unwrap_or(&empty),
        single(&metadata, "requires-python")?,
        metadata.get("provides-extra").unwrap_or(&empty),
        format!("{:x}", Sha256::digest(&contents)),
    ]))
}

fn run() -> Result<()> {
    let directory = std::env::args_os().nth(1).ok_or("usage: isora-wheelscan DIRECTORY")?;
    let mut paths = Vec::new();
    for entry in fs::read_dir(directory)? {
        let path = entry?.path();
        if path.extension().is_some_and(|ext| ext == "whl") {
            paths.push(path);
        } else if path.is_file() {
            return fail("wheelhouse contains a non-wheel file");
        }
    }
    paths.sort();
    let wheels: Result<Vec<Value>> = paths.par_iter().map(scan).collect();
    println!("{}", serde_json::to_string(&wheels?)?);
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("isora-wheelscan: {error}");
            ExitCode::from(2)
        }
    }
}
