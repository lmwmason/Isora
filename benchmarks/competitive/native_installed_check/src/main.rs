//! Experimental dependency check for one ordinary installed-wheel directory.

mod discovery;

use pep508_rs::pep440_rs::{Version, VersionSpecifiers};
use pep508_rs::{MarkerEnvironment, PackageName, Requirement, VerbatimUrl, VersionOrUrl};
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::error::Error;
use std::ffi::{OsStr, OsString};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
type Finding = (&'static str, String, String, &'static str);

struct Distribution {
    version: Version,
    raw_version: String,
    python: Option<String>,
    requirements: Vec<String>,
}

fn read_distribution(path: &Path) -> Result<(PackageName, Distribution)> {
    let text = fs::read_to_string(path)?;
    let mut name = None;
    let mut version = None;
    let mut python = None;
    let mut requirements = Vec::new();
    for line in text.lines().take_while(|line| !line.is_empty()) {
        let (header, value) = line
            .split_once(':')
            .filter(|(header, _)| {
                !header.is_empty() && header.bytes().all(|b| b.is_ascii_graphic())
            })
            .ok_or("folded or malformed metadata header")?;
        let value = value.trim_start_matches([' ', '\t']);
        match header.to_ascii_lowercase().as_str() {
            "name" if name.is_none() => name = Some(value.parse()?),
            "version" if version.is_none() => version = Some(value),
            "requires-python" if python.is_none() => python = Some(value.to_owned()),
            "requires-dist" => requirements.push(value.to_owned()),
            _ => {}
        }
    }
    let raw_version = version.ok_or("missing Version header")?.to_owned();
    Ok((
        name.ok_or("missing Name header")?,
        Distribution {
            version: raw_version.parse()?,
            raw_version,
            python,
            requirements,
        },
    ))
}

fn inventory(root: &Path) -> Result<BTreeMap<PackageName, Distribution>> {
    let mut packages = BTreeMap::new();
    for entry in fs::read_dir(root)? {
        let path = entry?.path();
        match path.extension().and_then(|value| value.to_str()) {
            Some("dist-info") => {
                let (name, package) = read_distribution(&path.join("METADATA"))
                    .map_err(|err| format!("{}: {err}", path.display()))?;
                if packages.insert(name, package).is_some() {
                    return Err("duplicate installed distribution".into());
                }
            }
            Some("egg-info" | "egg-link") => return Err("legacy distribution metadata".into()),
            _ => {}
        }
    }
    Ok(packages)
}

fn check(
    packages: &BTreeMap<PackageName, Distribution>,
    environment: &MarkerEnvironment,
) -> Result<BTreeSet<Finding>> {
    let mut findings = BTreeSet::new();
    let mut requirements = HashMap::new();
    let names: Vec<_> = packages.keys().collect();
    let indices: HashMap<_, _> = names
        .iter()
        .enumerate()
        .map(|(i, name)| (*name, i))
        .collect();
    let mut edges = vec![Vec::new(); names.len()];
    for (parent, (name, pkg)) in packages.iter().enumerate() {
        let pin = || format!("{name}=={}", pkg.raw_version);
        for text in &pkg.requirements {
            let requirement = match requirements.entry(text.as_str()) {
                std::collections::hash_map::Entry::Occupied(entry) => entry.into_mut(),
                std::collections::hash_map::Entry::Vacant(entry) => {
                    entry.insert(text.parse::<Requirement<VerbatimUrl>>()?)
                }
            };
            if !requirement.evaluate_markers(environment, &[]) {
                continue;
            }
            let child = &requirement.name;
            if let Some(installed) = packages.get(child) {
                edges[parent].push(indices[child]);
                if let Some(VersionOrUrl::VersionSpecifier(spec)) = &requirement.version_or_url {
                    if !spec.contains(&installed.version) {
                        let mut clauses: Vec<_> = spec.iter().map(ToString::to_string).collect();
                        clauses.sort_unstable();
                        findings.insert((
                            "conflict",
                            child.to_string(),
                            format!(
                                "{} requires {child}{} but {child}=={} is present",
                                pin(),
                                clauses.join(","),
                                installed.raw_version
                            ),
                            "metadata-conflict",
                        ));
                    }
                }
            } else {
                findings.insert((
                    "missing",
                    child.to_string(),
                    format!("{} requires {text} but it is not present", pin()),
                    "metadata-conflict",
                ));
            }
        }
        if let Some(target) = pkg.python.as_deref().filter(|s| !s.is_empty()) {
            let version = environment.python_full_version();
            let finding = match target.parse::<VersionSpecifiers>() {
                Ok(spec) if spec.contains(&version.version) => continue,
                Ok(_) => (
                    "python",
                    name.to_string(),
                    format!("{} requires Python {target} but target is {version}", pin()),
                    "metadata-conflict",
                ),
                Err(_) => (
                    "metadata",
                    name.to_string(),
                    format!("{} has unreadable Requires-Python '{target}'", pin()),
                    "unknown",
                ),
            };
            findings.insert(finding);
        }
    }
    for component in cycles(&edges) {
        let members: Vec<_> = component.iter().map(|&i| names[i].as_ref()).collect();
        findings.insert((
            "cycle",
            members[0].to_owned(),
            format!("circular dependency: {}", members.join(" <-> ")),
            "inferred",
        ));
    }
    Ok(findings)
}

fn cycles(edges: &[Vec<usize>]) -> Vec<Vec<usize>> {
    let mut visited = vec![false; edges.len()];
    let mut finish = Vec::with_capacity(edges.len());
    for root in 0..edges.len() {
        if visited[root] {
            continue;
        }
        visited[root] = true;
        let mut stack = vec![(root, edges[root].iter())];
        while let Some((node, children)) = stack.last_mut() {
            if let Some(&child) = children.next() {
                if !visited[child] {
                    visited[child] = true;
                    stack.push((child, edges[child].iter()));
                }
            } else {
                finish.push(*node);
                stack.pop();
            }
        }
    }
    let mut reverse = vec![Vec::new(); edges.len()];
    for (parent, children) in edges.iter().enumerate() {
        for &child in children {
            reverse[child].push(parent);
        }
    }
    let mut assigned = vec![false; edges.len()];
    let mut result = Vec::new();
    for root in finish.into_iter().rev() {
        if assigned[root] {
            continue;
        }
        let mut component = Vec::new();
        let mut stack = vec![root];
        assigned[root] = true;
        while let Some(node) = stack.pop() {
            component.push(node);
            for &parent in &reverse[node] {
                if !assigned[parent] {
                    assigned[parent] = true;
                    stack.push(parent);
                }
            }
        }
        if component.len() > 1 || edges[root].contains(&root) {
            component.sort_unstable();
            result.push(component);
        }
    }
    result
}

fn emit(findings: &BTreeSet<Finding>, json_mode: bool) -> Result<ExitCode> {
    let has_conflicts = findings
        .iter()
        .any(|(kind, ..)| matches!(*kind, "missing" | "conflict" | "python"));
    let report: Vec<_> = findings
        .iter()
        .map(|(kind, package, message, level)| {
            json!({"kind": kind, "package": package, "message": message, "level": level})
        })
        .collect();
    if json_mode {
        println!(
            "{}",
            serde_json::to_string_pretty(&json!({
                "schema": "isora.check/1",
                "origin": "installed",
                "has_conflicts": has_conflicts,
                "findings": report,
                "explanation": null,
                "diagnostics": [],
            }))?
        );
    } else if findings.is_empty() {
        println!("No dependency problems found (installed).");
    } else {
        println!("{} finding(s) (installed):", findings.len());
        for (kind, _, message, level) in findings {
            println!("  [{level}] {kind}: {message}");
        }
    }
    Ok(if has_conflicts {
        ExitCode::from(1)
    } else {
        ExitCode::SUCCESS
    })
}

fn python_cli(python: &Path, args: &[OsString]) -> Result<ExitCode> {
    let mut command = Command::new(python);
    command.args(["-m", "isora"]).args(args);
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        Err(command.exec().into())
    }
    #[cfg(not(unix))]
    {
        let status = command.status()?;
        Ok(ExitCode::from(status.code().unwrap_or(2) as u8))
    }
}

fn check_cli(python: &Path, args: &[OsString], json_mode: bool) -> Result<ExitCode> {
    match discovery::discover(python).and_then(|(site, env)| check(&inventory(&site)?, &env)) {
        Ok(findings) => emit(&findings, json_mode),
        Err(err) if std::env::var_os("ISORA_BENCH_REQUIRE_NATIVE").is_some() => Err(err),
        Err(_) => python_cli(python, args),
    }
}

fn cli_python() -> PathBuf {
    let name = if cfg!(windows) {
        "python.exe"
    } else {
        "python"
    };
    std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(|bin| bin.join(name)))
        .filter(|python| python.is_file())
        .or_else(|| {
            let bin = if cfg!(windows) { "Scripts" } else { "bin" };
            std::env::var_os("VIRTUAL_ENV")
                .map(|root| PathBuf::from(root).join(bin).join(name))
                .filter(|python| python.is_absolute() && python.is_file())
        })
        .unwrap_or_else(|| PathBuf::from(if cfg!(windows) { name } else { "python3" }))
}

fn launcher(args: &[OsString]) -> Result<ExitCode> {
    let python = cli_python();
    match args
        .iter()
        .map(|arg| arg.to_str())
        .collect::<Vec<_>>()
        .as_slice()
    {
        [Some("check"), Some("--source"), Some("installed")] => check_cli(&python, args, false),
        [Some("check"), Some("--source"), Some("installed"), Some("--json")]
        | [Some("check"), Some("--json"), Some("--source"), Some("installed")] => {
            check_cli(&python, args, true)
        }
        _ => python_cli(&python, args),
    }
}

fn run() -> Result<ExitCode> {
    let mut argv = std::env::args_os();
    let executable = argv.next().unwrap_or_default();
    let args: Vec<_> = argv.collect();
    if Path::new(&executable).file_stem() == Some(OsStr::new("isora")) {
        return launcher(&args);
    }
    let [first, second] = args.as_slice() else {
        return Err(
            "usage: isora-native-check-bench --python PYTHON | SITE_PACKAGES MARKERS_JSON".into(),
        );
    };
    if first == "--python" {
        let check_args = ["check", "--source", "installed", "--json"].map(OsString::from);
        check_cli(Path::new(second), &check_args, true)
    } else {
        let environment = serde_json::from_slice(&fs::read(second)?)?;
        emit(&check(&inventory(Path::new(first))?, &environment)?, true)
    }
}

fn main() -> ExitCode {
    run().unwrap_or_else(|err| {
        eprintln!("{err}");
        ExitCode::from(2)
    })
}

#[cfg(test)]
mod tests {
    use super::cycles;

    #[test]
    fn handles_deep_cycles_without_recursion() {
        let size = 10_000;
        let mut edges: Vec<_> = (1..size).map(|next| vec![next]).collect();
        edges.push(vec![size - 2]);
        assert_eq!(cycles(&edges), vec![vec![size - 2, size - 1]]);
    }
}
