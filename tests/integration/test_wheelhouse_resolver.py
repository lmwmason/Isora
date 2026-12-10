"""Compare in-process local wheel resolution with an independent pip run."""

import pytest

from isora.exceptions import NoMatchingDistribution, ResolutionError, ResolutionImpossible
from isora.repair import repair_roots
from isora.resolver import IndexConfig, PipResolver, WheelhouseResolver

from ..fixtures.wheels import build_wheel


def test_wheelhouse_repairs_conflict_and_matches_pip(tmp_path):
    build_wheel(tmp_path, "common", "1.0")
    build_wheel(tmp_path, "common", "2.0")
    build_wheel(tmp_path, "app", "1.0", ["common<2"])
    build_wheel(tmp_path, "app", "2.0", ["common>=2"])
    build_wheel(tmp_path, "plugin", "1.0", ["common>=2"])
    build_wheel(tmp_path, "app", "3.0", requires_python=">=99")
    roots = ["app==1.0", "plugin==1.0"]
    resolver = WheelhouseResolver(tmp_path)

    assert resolver.versions("app") == ["2.0", "1.0"]
    with pytest.raises(ResolutionImpossible):
        resolver.resolve(roots)
    plans = repair_roots(
        resolver, roots, protected=["plugin"], first_valid=True, include_partition=False
    )

    assert len(plans) == 1
    assert {change.package for change in plans[0].changes} == {"app"}
    pip = PipResolver(IndexConfig(no_index=True, find_links=(str(tmp_path),)))
    assert plans[0].resolution == pip.resolve(plans[0].requirements)


def test_wheelhouse_evaluates_markers_and_rejects_unsupported_roots(tmp_path):
    build_wheel(
        tmp_path,
        "app",
        "1",
        ['missing; python_version < "3"', 'dep; python_version >= "3"'],
    )
    build_wheel(tmp_path, "dep", "1")
    resolver = WheelhouseResolver(tmp_path)

    result = resolver.resolve(["app", 'dep; python_version < "3"'])
    assert result.pins() == ["app==1", "dep==1"]
    assert {pkg.name for pkg in result.packages if pkg.requested} == {"app"}
    assert all(pkg.hashes[0].startswith("sha256:") for pkg in result.packages)
    with pytest.raises(NoMatchingDistribution):
        resolver.resolve(["missing"])
    assert resolver.resolve(["app[unknown-extra]"]).get("app").extras == ()
    with pytest.raises(ResolutionError, match="direct URL"):
        resolver.resolve(["app @ https://example.invalid/app.whl"])


def test_wheelhouse_rejects_ambiguous_release(tmp_path):
    build_wheel(tmp_path, "app", "1")
    build_wheel(tmp_path, "app", "1.0")
    with pytest.raises(ResolutionError, match="ambiguous wheel"):
        WheelhouseResolver(tmp_path)


def test_small_wheel_retries_a_short_unbuffered_read(tmp_path, monkeypatch):
    from hashlib import sha256
    from os import read

    from isora.resolver import wheelhouse

    wheel = build_wheel(tmp_path, "app", "1")

    monkeypatch.setattr(wheelhouse, "read_fd", lambda fd, size: read(fd, max(size // 2, 1)))
    package = WheelhouseResolver(tmp_path).resolve(["app"]).get("app")
    assert package.hashes == (f"sha256:{sha256(wheel.read_bytes()).hexdigest()}",)


def test_wheelhouse_version_order_preserves_raw_version_for_arbitrary_equality(tmp_path):
    from packaging.specifiers import SpecifierSet

    build_wheel(tmp_path, "app", "01")
    build_wheel(tmp_path, "app", "2+vendor")
    resolver = WheelhouseResolver(tmp_path)

    assert resolver.versions("app") == ["2+vendor", "01"]
    assert resolver.resolve(["app"]).get("app").version == "2+vendor"
    if SpecifierSet("===01").contains("01"):
        assert resolver.resolve(["app===01"]).get("app").version == "01"
    else:
        with pytest.raises(NoMatchingDistribution):
            resolver.resolve(["app===01"])


def test_wheelhouse_rejects_zip_without_wheel_metadata(tmp_path):
    from zipfile import ZipFile

    with ZipFile(tmp_path / "app-1-py3-none-any.whl", "w") as archive:
        archive.writestr("app-1.dist-info/METADATA", "Name: app\nVersion: 1\n")

    with pytest.raises(ResolutionError, match="cannot read wheel"):
        WheelhouseResolver(tmp_path)


def test_wheelhouse_accepts_folded_dependency_headers(tmp_path):
    build_wheel(tmp_path, "app", "1", ["dep>=1,\n <2"])
    build_wheel(tmp_path, "dep", "1")
    build_wheel(tmp_path, "dep", "2")

    assert WheelhouseResolver(tmp_path).resolve(["app"]).pins() == ["app==1", "dep==1"]


def test_parallel_wheelhouse_scan_matches_serial_and_streaming(tmp_path, monkeypatch):
    build_wheel(tmp_path, "app", "1", ["dep>=1"])
    build_wheel(tmp_path, "dep", "1")
    build_wheel(tmp_path, "dep", "2")
    serial = WheelhouseResolver(tmp_path).resolve(["app"])
    assert WheelhouseResolver(tmp_path, workers=2).resolve(["app"]) == serial

    monkeypatch.setattr("isora.resolver.wheelhouse._IN_MEMORY_WHEEL", 1)
    assert WheelhouseResolver(tmp_path).resolve(["app"]) == serial


def test_small_deflated_wheel_uses_bounded_metadata_reader(tmp_path, monkeypatch):
    from zipfile import ZIP_DEFLATED, ZipFile

    path = build_wheel(tmp_path, "app", "1")
    with ZipFile(path) as wheel:
        files = {name: wheel.read(name) for name in wheel.namelist()}
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as wheel:
        for name, contents in files.items():
            wheel.writestr(name, contents)

    def unexpected_fallback(*args, **kwargs):
        pytest.fail("ordinary deflated wheel should use the small-archive reader")

    monkeypatch.setattr("isora.resolver.wheelhouse.ZipFile", unexpected_fallback)
    assert WheelhouseResolver(tmp_path).resolve(["app"]).pins() == ["app==1"]


def test_small_wheel_rejects_corrupt_metadata_crc(tmp_path):
    path = build_wheel(tmp_path, "app", "1")
    contents = path.read_bytes().replace(b"Metadata-Version: 2.1", b"Metadata-Version: 2.0", 1)
    path.write_bytes(contents)

    with pytest.raises(ResolutionError, match="CRC"):
        WheelhouseResolver(tmp_path)


def test_small_wheel_with_zip_comment_matches_streaming_reader(tmp_path, monkeypatch):
    from zipfile import ZipFile

    path = build_wheel(tmp_path, "app", "1")
    with ZipFile(path, "a") as wheel:
        wheel.comment = b"read with the general ZIP parser"
    ordinary = WheelhouseResolver(tmp_path).resolve(["app"])

    monkeypatch.setattr("isora.resolver.wheelhouse._IN_MEMORY_WHEEL", 1)
    assert WheelhouseResolver(tmp_path).resolve(["app"]) == ordinary


def test_wheelhouse_resolves_transitive_extras_and_backtracks_to_compatible_version(tmp_path):
    build_wheel(tmp_path, "app", "1", ['plugin[fast]; extra == "feature"'])
    build_wheel(tmp_path, "plugin", "1", ['shared==1; extra == "fast"'])
    build_wheel(tmp_path, "plugin", "2", ['shared==2; extra == "fast"'])
    build_wheel(tmp_path, "shared", "1")
    build_wheel(tmp_path, "shared", "2")
    roots = ["app[feature]", "shared==1"]
    resolver = WheelhouseResolver(tmp_path)

    assert resolver.resolve(["app"]).pins() == ["app==1"]
    result = resolver.resolve(roots)
    assert result.pins() == ["app==1", "plugin==1", "shared==1"]
    assert result.get("app").extras == ("feature",)
    assert result.get("plugin").extras == ("fast",)
    pip = PipResolver(IndexConfig(no_index=True, find_links=(str(tmp_path),)))
    assert result.pins() == pip.resolve(roots).pins()


def test_wheelhouse_does_not_use_local_version_for_activated_direct_url(tmp_path):
    build_wheel(
        tmp_path,
        "app",
        "1",
        ['dep @ https://example.invalid/dep.whl ; extra == "remote"'],
    )
    build_wheel(tmp_path, "dep", "1")
    resolver = WheelhouseResolver(tmp_path)

    assert resolver.resolve(["app"]).pins() == ["app==1"]
    with pytest.raises(ResolutionError, match="direct URL"):
        resolver.resolve(["app[remote]"])


def test_cli_wheelhouse_repair_is_read_only_and_keeps_manifest_constraints(
    tmp_path, capsys, monkeypatch
):
    import json

    from isora.cli import main

    wheels = tmp_path / "wheels"
    build_wheel(wheels, "shared", "1")
    build_wheel(wheels, "shared", "2")
    for version, pin in (("1", "1"), ("2", "2"), ("3", "2")):
        build_wheel(wheels, "app", version, [f"shared=={pin}"])
    build_wheel(wheels, "plugin", "1", ["shared==2"])
    requirements = "-c constraints.txt\napp==1\nplugin==1\n"
    (tmp_path / "requirements.txt").write_text(requirements)
    (tmp_path / "constraints.txt").write_text("app<3\n")
    (tmp_path / "pyproject.toml").write_text('[tool.isora]\nprotected = ["plugin"]\n')

    def unexpected_pip(*args, **kwargs):
        pytest.fail("the native repair should not run pip")

    monkeypatch.setattr(PipResolver, "resolve", unexpected_pip)
    status = main(
        [
            "repair",
            "--project",
            str(tmp_path),
            "--wheelhouse",
            str(wheels),
            "--first-valid",
            "--json",
        ]
    )

    assert status == 0
    result = json.loads(capsys.readouterr().out)
    assert result["conflict"]
    assert result["plans"][0]["pins"] == ["app==2", "plugin==1", "shared==2"]
    assert (tmp_path / "requirements.txt").read_text() == requirements

    assert (
        main(["repair", "--project", str(tmp_path), "--wheelhouse", str(wheels), "--first-valid"])
        == 0
    )
    assert "(selects app==2)" in capsys.readouterr().out


def test_wheelhouse_reuses_pins_but_keeps_caller_marker_maps_independent(tmp_path):
    build_wheel(tmp_path, "app", "1")
    build_wheel(tmp_path, "app", "2")
    resolver = WheelhouseResolver(tmp_path)

    first = resolver.resolve(["app==1"])
    assert isinstance(first.marker_environment, dict)
    first.marker_environment["python_version"] = "0.0"
    again = resolver.resolve(["app==1"])
    other = resolver.resolve(["app==2"])

    assert again.pins() == ["app==1"]
    assert other.pins() == ["app==2"]
    assert again.marker_environment["python_version"] != "0.0"
    assert resolver._resolve_snapshot.cache_info().hits == 1


def test_wheelhouse_prefers_compatible_platform_wheel_with_pip_parity(tmp_path):
    from packaging.tags import sys_tags

    platform_tag = next(tag for tag in sys_tags() if tag.platform != "any")
    build_wheel(tmp_path, "app", "1", ["generic==1"], build="9")
    platform = build_wheel(
        tmp_path, "app", "1", ["native==1"], tag=str(platform_tag), build="1", purelib=False
    )
    build_wheel(tmp_path, "generic", "1")
    build_wheel(tmp_path, "native", "1")
    # The incompatible candidate must be filtered before reading the archive.
    (tmp_path / "app-9-cp99-cp99-win_amd64.whl").write_bytes(b"not a zip archive")
    backend = WheelhouseResolver(tmp_path)

    result = backend.resolve(["app"])
    assert backend.versions("app") == ["1"]
    assert result.pins() == ["app==1", "native==1"]
    assert result.get("app").source == platform.name
    pip = PipResolver(IndexConfig(no_index=True, find_links=(str(tmp_path),)))
    assert result == pip.resolve(["app"])


def test_wheelhouse_prefers_higher_build_within_a_compatible_tag(tmp_path):
    build_wheel(tmp_path, "app", "1", build="1")
    expected = build_wheel(tmp_path, "app", "1", build="2")

    result = WheelhouseResolver(tmp_path).resolve(["app"])
    pip = PipResolver(IndexConfig(no_index=True, find_links=(str(tmp_path),)))
    assert result.get("app").source == expected.name
    assert result == pip.resolve(["app"])

    build_wheel(tmp_path, "app", "1", build="3", requires_python=">=99")
    assert WheelhouseResolver(tmp_path).resolve(["app"]) == result


def test_wheelhouse_leaves_lower_ranked_build_unopened(tmp_path):
    (tmp_path / "app-1-1-py3-none-any.whl").write_bytes(b"not a zip archive")
    preferred = build_wheel(tmp_path, "app", "1", build="2")

    assert WheelhouseResolver(tmp_path).resolve(["app"]).get("app").source == preferred.name


def test_wheelhouse_rejects_platform_tags_that_disagree_with_archive(tmp_path):
    from packaging.tags import sys_tags

    tag = next(tag for tag in sys_tags() if tag.platform != "any")
    wheel = build_wheel(tmp_path, "app", "1")
    assert WheelhouseResolver(tmp_path).resolve(["app"]).pins() == ["app==1"]
    wheel.rename(tmp_path / f"app-1-{tag}.whl")

    with pytest.raises(ResolutionError, match="unsupported WHEEL metadata"):
        WheelhouseResolver(tmp_path)


@pytest.mark.slow
def test_verify_installs_selected_artifact_and_keys_cache_by_hash(tmp_path, monkeypatch, capsys):
    import json

    from isora.cli import main

    monkeypatch.setenv("ISORA_CACHE_DIR", str(tmp_path / "cache"))
    wheels = tmp_path / "wheelhouse"
    build_wheel(wheels, "app", "1", build="2")
    build_wheel(wheels, "app", "1", build="3", requires_python=">=99")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "artifact-check"\nversion = "1"\ndependencies = ["app==1"]\n'
    )
    args = [
        "verify",
        "--project",
        str(tmp_path),
        "--wheelhouse",
        str(wheels),
        "--backend",
        "pip",
        "--allow-install",
        "--import",
        "app",
        "--json",
    ]

    assert main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["evidence"] == "import-verified"

    build_wheel(wheels, "app", "1", build="2", body="UPDATED = True")
    assert main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["evidence"] == "import-verified"
    assert second["environments"][0]["fingerprint"] != first["environments"][0]["fingerprint"]


@pytest.fixture(scope="session")
def wheelscan():
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    if sys.platform != "linux" or shutil.which("cargo") is None:
        pytest.skip("needs Linux and cargo")
    crate = Path(__file__).parents[2] / "benchmarks/competitive/native_wheelscan"
    subprocess.run(["cargo", "build", "--release", "--locked"], cwd=crate, check=True)
    return crate / "target/release/isora-wheelscan"


def test_native_scan_matches_python_scan_and_falls_back(tmp_path, monkeypatch, wheelscan):
    build_wheel(tmp_path, "common", "1.0")
    build_wheel(tmp_path, "common", "2.0")
    build_wheel(tmp_path, "old", "1.0", requires_python=">=99")
    build_wheel(tmp_path, "app", "1.0", ["common<2", 'extra; extra == "x"'])
    roots = ["app"]
    expected = WheelhouseResolver(tmp_path).resolve(roots)

    monkeypatch.setenv("ISORA_WHEELSCAN", str(wheelscan))
    native = WheelhouseResolver(tmp_path)
    assert native.resolve(roots).packages == expected.packages
    assert native.versions("old") == []

    build_wheel(tmp_path, "pre", "1.0rc1")  # unsupported, so the Python reader must report it
    with pytest.raises(ResolutionError):
        WheelhouseResolver(tmp_path)
    monkeypatch.setenv("ISORA_WHEELSCAN", str(tmp_path / "missing"))
    with pytest.raises(ResolutionError):
        WheelhouseResolver(tmp_path)
