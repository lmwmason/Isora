"""Verify conflicting package versions with Isora and Depfix in fresh host processes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
from contextlib import suppress
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path

from packaging.utils import parse_wheel_filename

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.fixtures.wheels import build_wheel  # noqa: E402

CASES = {
    "pure-python-transitive": (
        ("bench-old==1.0", "bench-new==1.0"),
        ("bench_old", "bench_new"),
        ("1.0", "2.0"),
    ),
    "boto3-with-botocore": (
        ("boto3==1.34.0", "boto3==1.36.0"),
        ("boto3", "boto3"),
        ("1.34.0/1.34.162", "1.36.0/1.36.26"),
    ),
    "native-numpy": (
        ("numpy==1.26.4", "numpy==2.2.0"),
        ("numpy", "numpy"),
        ("1.26.4", "2.2.0"),
    ),
}


def build_fixtures(root: Path, wheelhouse: Path) -> dict[str, str]:
    wheels = root / "wheels"
    for release in ("1.0", "2.0"):
        build_wheel(wheels, "bench-shared", release, body="def probe(): return __version__\n")
    for consumer, release in (("bench-old", "1.0"), ("bench-new", "2.0")):
        build_wheel(
            wheels, consumer, "1.0", (f"bench-shared=={release}",),
            body="def probe():\n    from bench_shared import probe as shared_probe\n"
                 "    return shared_probe()\n",
        )  # fmt: skip
    for name, releases in {
        "numpy": ("1.26.4", "2.2.0"),
        "boto3": ("1.34.0", "1.36.0"),
        "botocore": ("1.34.162", "1.36.26"),
    }.items():
        for release in releases:
            if not list(wheelhouse.glob(f"{name}-{release}-*.whl")):
                raise ValueError(f"missing wheel for {name}=={release}")
    hashes = {}
    for wheel in sorted(wheelhouse.glob("*.whl")):
        shutil.copy(wheel, wheels)
        with wheel.open("rb") as handle:
            hashes[wheel.name] = hashlib.file_digest(handle, "sha256").hexdigest()

    links: dict[str, list[str]] = {}
    for wheel in sorted(wheels.glob("*.whl")):
        name, _, _, _ = parse_wheel_filename(wheel.name)
        links.setdefault(name, []).append(f'<a href="../../wheels/{wheel.name}">{wheel.name}</a>')
    for name, anchors in links.items():
        page = root / "simple" / name / "index.html"
        page.parent.mkdir(parents=True)
        page.write_text("<html><body>" + "\n".join(anchors) + "</body></html>", encoding="utf-8")
    return hashes


def probe(case: str, tool: str, root: Path, index_url: str) -> dict:
    requirements, modules, expected = CASES[case]
    values = []
    try:
        if tool == "isora":
            from isora import Session
            from isora.resolver import IndexConfig

            index = IndexConfig(find_links=(str(root / "wheels"),), no_index=True)
            with Session(
                authorize_install=True, index=index, backend="uv", cache_dir=root / "isora",
                call_timeout=30,
            ) as session:  # fmt: skip
                if case == "pure-python-transitive":
                    session.prepare(requirements)
                loaded = [
                    session.load(req, module)
                    for req, module in zip(requirements, modules, strict=True)
                ]
                values = check_calls(case, loaded)
        else:
            import depfix

            depfix.configure(
                cache_dir=root / "depfix",
                cache_auto_cleanup=False,
                index_url=index_url,
                uv=Path(sys.executable).with_name("uv"),
            )
            loaded = []
            for req, module in zip(requirements, modules, strict=True):
                loaded.append(depfix.import_module(req, module=module))
                values.append(loaded[-1].__version__)
            values = check_calls(case, loaded)
    except Exception as exc:
        return {
            "status": "error",
            "values_before_error": values,
            "exception": type(exc).__name__,
            "detail": str(exc)
            .replace(str(root), "<fixture>")
            .replace(str(ROOT), "<repo>")
            .replace(index_url.rstrip("/"), "<local-index>"),
        }
    return {"status": "pass" if values == list(expected) * 2 else "wrong-result", "values": values}


def check_calls(case: str, modules: list) -> list:
    values = []
    for _ in range(2):
        for module in modules:
            if case == "pure-python-transitive":
                values.append(module.probe())
            elif case == "boto3-with-botocore":
                regions = module.Session().get_available_regions("s3")
                if "us-east-1" not in regions:
                    raise ValueError("S3 endpoint metadata is missing us-east-1")
                values.append(f"{module.__version__}/{module.session.botocore.__version__}")
            else:
                result = int(module.arange(10).sum())
                values.append(module.__version__ if result == 45 else {"incorrect_sum": result})
    return values


class LocalIndexHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass

    def copyfile(self, source, outputfile) -> None:
        # Some clients close a metadata probe as soon as they have enough bytes.
        with suppress(BrokenPipeError, ConnectionResetError):
            super().copyfile(source, outputfile)


def local_tls(root: Path) -> tuple[ssl.SSLContext, Path]:
    ca, ca_key = root / "ca.pem", root / "ca-key.pem"
    cert, key, csr = root / "leaf.pem", root / "leaf-key.pem", root / "leaf.csr"
    commands = (
        ["req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=Isora benchmark fixture CA", "-keyout", str(ca_key), "-out", str(ca)],
        ["req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=127.0.0.1",
         "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(csr)],
        ["x509", "-req", "-in", str(csr), "-CA", str(ca), "-CAkey", str(ca_key),
         "-CAcreateserial", "-days", "1", "-copy_extensions", "copy", "-out", str(cert)],
    )  # fmt: skip
    for command in commands:
        subprocess.run(["openssl", *command], check=True, capture_output=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    return tls, ca


def run_probe(case: str, tool: str, root: Path, index_url: str, ca: Path) -> dict:
    command = [sys.executable, __file__, "--probe", case, tool, str(root), index_url]
    env = {
        **os.environ,
        "UV_CACHE_DIR": str(root / "uv-cache"),
        "SSL_CERT_FILE": str(ca),
        "ISORA_CACHE_DIR": str(root / "isora-cache"),
        "AWS_EC2_METADATA_DISABLED": "true",
    }
    try:
        proc = subprocess.run(
            command, cwd=root, env=env, check=False, text=True, capture_output=True, timeout=120
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "timeout_seconds": 120}
    if proc.returncode != 0:
        detail = (proc.stdout + "\n" + proc.stderr).strip().replace(str(root), "<fixture>")
        return {"status": "process-error", "exit_code": proc.returncode, "detail": detail}
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--probe", nargs=4, metavar=("CASE", "TOOL", "ROOT", "INDEX"))
    args = parser.parse_args()
    if args.probe:
        case, tool, root, index_url = args.probe
        print(json.dumps(probe(case, tool, Path(root), index_url)))
        return
    if args.wheelhouse is None or args.out is None:
        parser.error("--wheelhouse and --out are required")
    results = []
    with tempfile.TemporaryDirectory(prefix="isora-isolation-") as tmp:
        root = Path(tmp)
        hashes = build_fixtures(root, args.wheelhouse)
        tls, ca = local_tls(root)
        handler = partial(LocalIndexHandler, directory=str(root))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            index_url = f"https://127.0.0.1:{server.server_port}/simple/"
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                for case, (_, _, expected) in CASES.items():
                    row = {"case": case, "expected": list(expected) * 2}
                    for tool in ("isora", "depfix"):
                        row[tool] = run_probe(case, tool, root, index_url, ca)
                    results.append(row)
            finally:
                server.shutdown()
                thread.join()
    data = {
        "python": platform.python_version(), "platform": platform.platform(),
        "tools": {name: version(name) for name in ("isora", "depfix", "uv")},
        "wheel_sha256": hashes, "cases": results,
    }  # fmt: skip
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
