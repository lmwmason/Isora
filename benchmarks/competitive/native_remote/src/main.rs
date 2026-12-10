//! Resolve root requirements against the PyPI simple JSON API using PEP 658 metadata.
//!
//! Input (stdin, JSON): {"roots": [...], "env": {...marker fields...}, "tags": [...],
//! "python": "3.13.15", "index": "https://pypi.org/simple"}.
//! Output (stdout, JSON): {"pins": [[name, version, filename, sha256], ...]}.
//! Exit code 2 means "unsupported or failed; use another resolver".

use pep508_rs::pep440_rs::{Version, VersionSpecifiers};
use pep508_rs::{ExtraName, MarkerEnvironment, MarkerEnvironmentBuilder, PackageName};
use pep508_rs::{Requirement, VerbatimUrl, VersionOrUrl};
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::error::Error;
use std::io::Read;
use std::process::ExitCode;
use std::str::FromStr;
use std::sync::{Arc, Mutex, OnceLock};

type Result<T> = std::result::Result<T, Box<dyn Error + Send + Sync>>;
type Req = Requirement<VerbatimUrl>;

#[derive(Deserialize)]
struct Input {
    roots: Vec<String>,
    env: HashMap<String, String>,
    tags: Vec<String>,
    python: String,
    index: String,
    cache: Option<std::path::PathBuf>,
}

#[derive(Deserialize)]
struct Page {
    files: Vec<RawFile>,
}

#[derive(Deserialize)]
struct RawFile {
    filename: String,
    url: String,
    #[serde(default)]
    hashes: HashMap<String, String>,
    #[serde(rename = "requires-python")]
    requires_python: Option<String>,
    #[serde(default)]
    yanked: serde_json::Value,
    #[serde(rename = "core-metadata", default)]
    core_metadata: serde_json::Value,
}

#[derive(Clone)]
struct File {
    filename: String,
    url: String,
    sha256: String,
    requires_python: String,
}

struct Release {
    version: Version,
    raw: String,
    file: File,
}

struct Meta {
    requires: Vec<Req>,
    raw: Vec<String>,
}

type Cell<T> = Arc<OnceLock<std::result::Result<Arc<T>, String>>>;

struct Fetcher {
    agent: ureq::Agent,
    index: String,
    cache: Option<std::path::PathBuf>,
    tags: HashSet<String>,
    digest: String,
    python: Version,
    projects: Mutex<HashMap<PackageName, Cell<Vec<Release>>>>,
    metas: Mutex<HashMap<String, Cell<Meta>>>,
}

fn truthy(value: &serde_json::Value) -> bool {
    !matches!(value, serde_json::Value::Null | serde_json::Value::Bool(false))
}

impl Fetcher {
    fn get(&self, url: &str, accept: &str) -> Result<Vec<u8>> {
        let mut last = None;
        for _ in 0..3 {
            match self.agent.get(url).set("Accept", accept).call() {
                Ok(response) => {
                    let mut body = Vec::new();
                    response.into_reader().read_to_end(&mut body)?;
                    return Ok(body);
                }
                Err(error @ ureq::Error::Status(404, _)) => return Err(error.into()),
                Err(error) => last = Some(error),
            }
        }
        Err(last.map_or_else(|| "request failed".into(), Into::into))
    }

    /// Fetch a project page, revalidating a cached copy with its ETag.
    fn project_body(&self, url: &str, name: &PackageName) -> Result<(Option<Vec<u8>>, Option<String>)> {
        let accept = "application/vnd.pypi.simple.v1+json";
        let Some(dir) = &self.cache else { return Ok((Some(self.get(url, accept)?), None)) };
        let (body_path, tag_path) = (dir.join(format!("p_{name}.json")), dir.join(format!("p_{name}.etag")));
        let sidecar = std::fs::read_to_string(&tag_path).ok();
        let mut cached = None;
        if let Some(meta) = &sidecar {
            // The sidecar holds the ETag and the max-age the server granted, one per line.
            let max_age: u64 = meta.lines().nth(1).and_then(|l| l.parse().ok()).unwrap_or(0);
            let age = std::fs::metadata(&body_path)
                .and_then(|m| m.modified())
                .ok()
                .and_then(|t| t.elapsed().ok())
                .map_or(u64::MAX, |d| d.as_secs());
            if age < max_age && body_path.is_file() {
                // Fresh: the caller reads the body from disk only if it needs it.
                return Ok((None, meta.lines().next().map(str::to_owned)));
            }
            cached = std::fs::read(&body_path).ok().map(|body| (body, meta.clone()));
        }
        let mut request = self.agent.get(url).set("Accept", accept);
        if let Some((_, tag)) = &cached {
            request = request.set("If-None-Match", tag.lines().next().unwrap_or(""));
        }
        let response = request.call()?;
        if response.status() == 304 {
            if let Some((body, meta)) = cached {
                // Restart the freshness window.
                let _ = std::fs::write(&body_path, &body);
                let _ = std::fs::write(&tag_path, &meta);
                return Ok((Some(body), meta.lines().next().map(str::to_owned)));
            }
        }
        let max_age = response
            .header("Cache-Control")
            .and_then(|v| v.split(',').find_map(|d| d.trim().strip_prefix("max-age=")?.parse::<u64>().ok()))
            .unwrap_or(0);
        let etag = response.header("ETag").map(str::to_owned);
        let tag = etag.as_ref().map(|t| format!("{t}\n{max_age}"));
        let mut body = Vec::new();
        response.into_reader().read_to_end(&mut body)?;
        if let Some(tag) = tag {
            let _ = std::fs::write(&body_path, &body).and_then(|()| std::fs::write(&tag_path, tag));
        }
        Ok((Some(body), etag))
    }

    fn compatible(&self, filename: &str) -> bool {
        let Some(stem) = filename.strip_suffix(".whl") else { return false };
        let parts: Vec<&str> = stem.split('-').collect();
        let [.., python, abi, platform] = parts.as_slice() else { return false };
        python.split('.').any(|p| {
            abi.split('.').any(|a| {
                platform.split('.').any(|l| self.tags.contains(&format!("{p}-{a}-{l}")))
            })
        })
    }

    fn load_project(&self, name: &PackageName) -> Result<Vec<Release>> {
        let url = format!("{}/{}/", self.index.trim_end_matches('/'), name);
        let (body, etag) = self.project_body(&url, name)?;
        // Compact copy of the filtered releases, valid for one ETag and one tag set.
        let compact = match (&self.cache, &etag) {
            (Some(dir), Some(etag)) => {
                Some((dir.join(format!("p_{name}.rel")), format!("{}\n{etag}\n", self.digest)))
            }
            _ => None,
        };
        if let Some((path, header)) = &compact {
            if let Some(text) = std::fs::read_to_string(path).ok().filter(|t| t.starts_with(header)) {
                let mut releases = Vec::new();
                for line in text[header.len()..].lines() {
                    let [raw, filename, url, sha256, requires_python] = line.split('\t').collect::<Vec<_>>()[..] else {
                        return Err("corrupt release cache".into());
                    };
                    releases.push(Release {
                        version: Version::from_str(raw)?,
                        raw: raw.to_owned(),
                        file: File {
                            filename: filename.to_owned(),
                            url: url.to_owned(),
                            sha256: sha256.to_owned(),
                            requires_python: requires_python.to_owned(),
                        },
                    });
                }
                return Ok(releases);
            }
        }
        let body = match body {
            Some(body) => body,
            None => std::fs::read(self.cache.as_ref().ok_or("missing cache")?.join(format!("p_{name}.json")))?,
        };
        let page: Page = serde_json::from_slice(&body)?;
        let mut best: BTreeMap<Version, Release> = BTreeMap::new();
        for file in page.files {
            if truthy(&file.yanked) || !self.compatible(&file.filename) || !truthy(&file.core_metadata) {
                continue;
            }
            if let Some(spec) = &file.requires_python {
                // Like pip, ignore files whose Requires-Python cannot be parsed.
                let Ok(specifiers) = VersionSpecifiers::from_str(spec) else { continue };
                if !specifiers.contains(&self.python) {
                    continue;
                }
            }
            let raw = file.filename.split('-').nth(1).ok_or("bad wheel filename")?.to_owned();
            let Ok(version) = Version::from_str(&raw) else { continue };
            let sha256 = file.hashes.get("sha256").cloned().ok_or("missing sha256")?;
            let candidate = Release {
                version: version.clone(),
                raw,
                file: File {
                    filename: file.filename,
                    url: file.url,
                    sha256,
                    requires_python: file.requires_python.clone().unwrap_or_default(),
                },
            };
            // Prefer the universal wheel, then the lexically first, for stable output.
            let rank = |r: &Release| (!r.file.filename.ends_with("-none-any.whl"), r.file.filename.clone());
            match best.get(&version) {
                Some(old) if rank(old) <= rank(&candidate) => {}
                _ => {
                    best.insert(version, candidate);
                }
            }
        }
        let releases: Vec<Release> = best.into_values().rev().collect();
        if let Some((path, header)) = &compact {
            let mut text = header.clone();
            for r in &releases {
                text.push_str(&format!(
                    "{}\t{}\t{}\t{}\t{}\n",
                    r.raw, r.file.filename, r.file.url, r.file.sha256, r.file.requires_python
                ));
            }
            let _ = std::fs::write(path, text);
        }
        Ok(releases)
    }

    fn project(&self, name: &PackageName) -> std::result::Result<Arc<Vec<Release>>, String> {
        let cell = self.projects.lock().unwrap().entry(name.clone()).or_default().clone();
        cell.get_or_init(|| self.load_project(name).map(Arc::new).map_err(|e| format!("{name}: {e}")))
            .clone()
    }

    fn load_meta(&self, url: &str) -> Result<Meta> {
        // The file URL contains its content hash, so cached metadata never goes stale.
        let path = self.cache.as_ref().map(|dir| {
            let safe: String = url.chars().filter(|c| c.is_ascii_alphanumeric()).collect();
            dir.join(format!("m_{}", &safe[safe.len().saturating_sub(120)..]))
        });
        let body = match path.as_ref().and_then(|p| std::fs::read(p).ok()) {
            Some(body) => body,
            None => {
                let body = self.get(&format!("{url}.metadata"), "*/*")?;
                if let Some(path) = &path {
                    let _ = std::fs::write(path, &body);
                }
                body
            }
        };
        let text = String::from_utf8(body)?;
        let mut folded: Vec<String> = Vec::new();
        for line in text.lines() {
            if line.is_empty() {
                break;
            }
            if line.starts_with([' ', '\t']) {
                let last = folded.last_mut().ok_or("bad metadata continuation")?;
                last.push(' ');
                last.push_str(line.trim_start());
            } else {
                folded.push(line.to_owned());
            }
        }
        let mut requires = Vec::new();
        let mut raw = Vec::new();
        for line in folded {
            if let Some((key, value)) = line.split_once(':') {
                if key.eq_ignore_ascii_case("requires-dist") {
                    requires.push(Req::from_str(value.trim())?);
                    raw.push(value.trim().to_owned());
                }
            }
        }
        Ok(Meta { requires, raw })
    }

    fn meta(&self, file: &File) -> std::result::Result<Arc<Meta>, String> {
        let cell = self.metas.lock().unwrap().entry(file.url.clone()).or_default().clone();
        cell.get_or_init(|| self.load_meta(&file.url).map(Arc::new).map_err(|e| format!("{}: {e}", file.filename)))
            .clone()
    }

    /// Fetch a project page and the newest release's metadata in the background.
    fn prefetch(self: &Arc<Self>, name: PackageName) {
        let me = Arc::clone(self);
        std::thread::spawn(move || {
            if let Ok(releases) = me.project(&name) {
                if let Some(top) = releases.iter().find(|r| !r.version.any_prerelease()) {
                    let _ = me.meta(&top.file);
                }
            }
        });
    }
}

#[derive(Clone)]
struct Chosen {
    index: usize, // position in the project's release list
    release: Arc<Vec<Release>>,
    meta: Arc<Meta>,
}

#[derive(Clone, Default)]
struct State {
    chosen: BTreeMap<PackageName, Chosen>,
    specs: HashMap<PackageName, Vec<(VersionSpecifiers, Option<PackageName>)>>,
    extras: HashMap<PackageName, BTreeSet<ExtraName>>,
    applied: HashSet<(PackageName, Option<ExtraName>)>,
    pending: Vec<PackageName>,
}

type Conflict = BTreeSet<PackageName>;

struct Solver {
    fetcher: Arc<Fetcher>,
    env: MarkerEnvironment,
    steps: usize,
}

enum Failure {
    Conflict(Conflict),
    Fatal(String),
}

impl Solver {
    /// Add the dependencies of `parent` that are active for its extras and not yet applied.
    fn apply(&self, state: &mut State, parent: &PackageName) -> std::result::Result<(), Failure> {
        let chosen = state.chosen[parent].clone();
        let active: Vec<ExtraName> = state.extras.get(parent).into_iter().flatten().cloned().collect();
        let mut groups: Vec<Option<&ExtraName>> = vec![None];
        groups.extend(active.iter().map(Some));
        for group in groups {
            if !state.applied.insert((parent.clone(), group.cloned())) {
                continue;
            }
            let extras: Vec<ExtraName> = group.cloned().into_iter().collect();
            for req in &chosen.meta.requires {
                // Dependencies guarded only by this extra come from the extras pass.
                let in_base = req.evaluate_markers(&self.env, &[]);
                let in_group = group.is_some() && req.evaluate_markers(&self.env, &extras);
                if (group.is_none() && !in_base) || (group.is_some() && (in_base || !in_group)) {
                    continue;
                }
                let child = req.name.clone();
                let spec = match &req.version_or_url {
                    None => VersionSpecifiers::from_iter([]),
                    Some(VersionOrUrl::VersionSpecifier(spec)) => spec.clone(),
                    Some(VersionOrUrl::Url(_)) => {
                        return Err(Failure::Fatal(format!("direct URL requirement on {child}")))
                    }
                };
                self.add(state, parent, &child, spec, req.extras.clone())?;
            }
        }
        Ok(())
    }

    fn add(
        &self,
        state: &mut State,
        parent: &PackageName,
        child: &PackageName,
        spec: VersionSpecifiers,
        extras: Vec<ExtraName>,
    ) -> std::result::Result<(), Failure> {
        state.specs.entry(child.clone()).or_default().push((spec.clone(), Some(parent.clone())));
        let mut new_extra = false;
        for extra in extras {
            new_extra |= state.extras.entry(child.clone()).or_default().insert(extra);
        }
        if let Some(chosen) = state.chosen.get(child) {
            let version = &chosen.release[chosen.index].version;
            if !spec.contains(version) {
                return Err(Failure::Conflict([parent.clone(), child.clone()].into()));
            }
            if new_extra {
                self.apply(state, child)?;
            }
        } else if !state.pending.contains(child) {
            state.pending.push(child.clone());
            self.fetcher.prefetch(child.clone());
        }
        Ok(())
    }

    fn solve(&mut self, mut state: State) -> std::result::Result<State, Failure> {
        self.steps += 1;
        if self.steps > 20_000 {
            return Err(Failure::Fatal("search budget exceeded".into()));
        }
        let Some(name) = (!state.pending.is_empty()).then(|| state.pending.remove(0)) else {
            return Ok(state);
        };
        if state.chosen.contains_key(&name) {
            return self.solve(state);
        }
        let releases = self.fetcher.project(&name).map_err(Failure::Fatal)?;
        let specs = state.specs.get(&name).cloned().unwrap_or_default();
        let origins: Conflict = specs.iter().filter_map(|(_, p)| p.clone()).collect();
        let allow_pre = specs.iter().any(|(s, _)| s.iter().any(|v| v.version().any_prerelease()));
        let mut culprits = origins.clone();
        let mut tried = false;
        for (index, release) in releases.iter().enumerate() {
            if (release.version.any_prerelease() && !allow_pre)
                || !specs.iter().all(|(s, _)| s.contains(&release.version))
            {
                continue;
            }
            tried = true;
            let meta = self.fetcher.meta(&release.file).map_err(Failure::Fatal)?;
            let mut next = state.clone();
            next.chosen.insert(name.clone(), Chosen { index, release: releases.clone(), meta });
            let outcome = self.apply(&mut next, &name).and_then(|()| self.solve(next));
            match outcome {
                Ok(done) => return Ok(done),
                Err(Failure::Fatal(message)) => return Err(Failure::Fatal(message)),
                Err(Failure::Conflict(conflict)) => {
                    if !conflict.contains(&name) {
                        return Err(Failure::Conflict(conflict)); // backjump past this decision
                    }
                    culprits.extend(conflict.into_iter().filter(|c| *c != name));
                }
            }
        }
        if !tried && releases.is_empty() {
            return Err(Failure::Fatal(format!("no compatible wheels for {name}")));
        }
        culprits.insert(name);
        Err(Failure::Conflict(culprits))
    }
}

fn run() -> Result<()> {
    let mut text = String::new();
    std::io::stdin().read_to_string(&mut text)?;
    let input: Input = serde_json::from_str(&text)?;
    let e = |key: &str| input.env.get(key).map(String::as_str).ok_or(format!("missing {key}"));
    let env = MarkerEnvironment::try_from(MarkerEnvironmentBuilder {
        implementation_name: e("implementation_name")?,
        implementation_version: e("implementation_version")?,
        os_name: e("os_name")?,
        platform_machine: e("platform_machine")?,
        platform_python_implementation: e("platform_python_implementation")?,
        platform_release: e("platform_release")?,
        platform_system: e("platform_system")?,
        platform_version: e("platform_version")?,
        python_full_version: e("python_full_version")?,
        python_version: e("python_version")?,
        sys_platform: e("sys_platform")?,
    })?;
    let fetcher = Arc::new(Fetcher {
        agent: ureq::AgentBuilder::new().max_idle_connections_per_host(32).build(),
        index: input.index,
        cache: input.cache,
        digest: {
            let mut tags = input.tags.clone();
            tags.sort_unstable();
            let mut hasher = std::hash::DefaultHasher::new();
            std::hash::Hash::hash(&(&tags, &input.python, 2u8), &mut hasher);
            std::hash::Hasher::finish(&hasher).to_string()
        },
        tags: input.tags.into_iter().collect(),
        python: Version::from_str(&input.python)?,
        projects: Mutex::default(),
        metas: Mutex::default(),
    });
    if let Some(dir) = &fetcher.cache {
        std::fs::create_dir_all(dir)?;
    }
    let mut solver = Solver { fetcher, env, steps: 0 };
    let mut state = State::default();
    let mut root_names = HashSet::new();
    for text in &input.roots {
        let req = Req::from_str(text)?;
        if !req.evaluate_markers(&solver.env, &[]) {
            continue;
        }
        let spec = match &req.version_or_url {
            None => VersionSpecifiers::from_iter([]),
            Some(VersionOrUrl::VersionSpecifier(spec)) => spec.clone(),
            Some(VersionOrUrl::Url(_)) => return Err("direct URL roots are unsupported".into()),
        };
        root_names.insert(req.name.clone());
        state.specs.entry(req.name.clone()).or_default().push((spec, None));
        for extra in &req.extras {
            state.extras.entry(req.name.clone()).or_default().insert(extra.clone());
        }
        if !state.pending.contains(&req.name) {
            state.pending.push(req.name.clone());
            solver.fetcher.prefetch(req.name.clone());
        }
    }
    let done = match solver.solve(state) {
        Ok(done) => done,
        Err(Failure::Fatal(message)) => return Err(message.into()),
        Err(Failure::Conflict(names)) => return Err(format!("no solution involving {names:?}").into()),
    };
    let roots: HashSet<PackageName> = root_names;
    let pins: Vec<_> = done
        .chosen
        .iter()
        .map(|(name, c)| {
            let r = &c.release[c.index];
            let extras: Vec<String> =
                done.extras.get(name).into_iter().flatten().map(ToString::to_string).collect();
            serde_json::json!({
                "name": name.to_string(),
                "version": r.raw,
                "filename": r.file.filename,
                "url": r.file.url,
                "sha256": r.file.sha256,
                "requires": c.meta.raw,
                "requires_python": if r.file.requires_python.is_empty() { None } else { Some(&r.file.requires_python) },
                "extras": extras,
                "requested": roots.contains(name),
            })
        })
        .collect();
    println!("{}", serde_json::json!({ "pins": pins }));
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("isora-remote-resolve: {error}");
            ExitCode::from(2)
        }
    }
}
