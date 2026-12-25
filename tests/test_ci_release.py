"""Релизный скрипт продукта (developer-ci/scripts/ci_templates/release.py) на поддельном API."""
import hashlib
import importlib.util
import json
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "skills" / "developer" / "developer-ci" / "scripts" / "ci_templates"

PROFILE = {
    "product": {"id": "demo", "name": "Demo"},
    "development": {"stack": "rust", "buildSystem": "cargo", "commands": {"build": "cargo build --release", "test": "cargo test"}},
    "platforms": [
        {"platform": "linux", "architectures": ["x86_64"], "artifact": "demo-linux-x86_64.tar.gz"},
        {"platform": "windows", "architectures": ["x86_64"], "artifact": "demo-windows-x86_64.zip"},
        {"platform": "android", "architectures": ["aarch64", "x86_64"], "artifact": "demo-android-arm64.apk"},
    ],
    "environments": ["tools", "stand-linux", "stand-windows"],
    "ci": {"provider": "gitea-actions", "maxActiveStands": 1},
}
COMMIT = "c0ffee1234567890"


def load(name):
    spec = importlib.util.spec_from_file_location(f"ci_template_{name}", TEMPLATES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeApi:
    """Поддельный API Gitea: теги, сравнение, коммиты, релизы и вложения."""

    def __init__(self, tags=(), refs=None, tag_objects=None, compares=None, commits=None, releases=None, assets=None):
        self.tags, self.refs, self.tag_objects = list(tags), refs or {}, tag_objects or {}
        self.compares, self.commits, self.releases, self.assets = compares or {}, commits or [], releases or {}, assets or {}
        self.calls = []
        self.uploaded = []

    def __call__(self, method, path, *, token=None, data=None, raw=False):
        self.calls.append((method, path))
        if method == "GET" and path.startswith("/repos/o/r/tags"):
            page = int(path.rsplit("page=", 1)[1]) if "page=" in path else 1
            return [{"name": name} for name in self.tags] if page == 1 else []
        if method == "GET" and path.startswith("/repos/o/r/git/refs/tags/"):
            return self.refs[path.rsplit("/", 1)[1]]
        if method == "GET" and path.startswith("/repos/o/r/git/tags/"):
            return self.tag_objects[path.rsplit("/", 1)[1]]
        if method == "GET" and path.startswith("/repos/o/r/compare/"):
            return self.compares[path.split("/compare/")[1]]
        if method == "GET" and path.startswith("/repos/o/r/commits"):
            page = int(path.rsplit("page=", 1)[1]) if "page=" in path else 1
            return self.commits if page == 1 else []
        if method == "GET" and path.startswith("/repos/o/r/releases/tags/"):
            tag = path.rsplit("/", 1)[1]
            if tag not in self.releases:
                raise self.failure("HTTP 404")
            return self.releases[tag]
        if method == "POST" and path == "/repos/o/r/releases":
            return {"id": 100, "assets": []}
        if method == "PATCH":
            return {"id": 100, "assets": list(self.releases.get("v1.0.0", {}).get("assets", []))}
        if method == "DELETE":
            return None
        if method == "GET" and "/releases/" in path and "/assets/" in path:
            # API отдаёт метаданные вложения; содержимое скачивается по browser_download_url
            return {"browser_download_url": f"https://fake.invalid/assets/{int(path.rsplit('/', 1)[1])}"}
        raise AssertionError((method, path))

    def upload(self, release_id, name, path):
        self.uploaded.append((name, hashlib.sha256(Path(path).read_bytes()).hexdigest()))


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        (self.base / ".harness").mkdir()
        (self.base / ".harness" / "project.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        self.common = load("common")
        self.common.ROOT = self.base
        self.common.PROFILE = self.base / ".harness" / "project.json"
        self.common.PRODUCT = self.base / "ci" / "product.json"
        # release.py импортирует общий модуль по имени `common`: подставляем подготовленный экземпляр
        previous = sys.modules.get("common")
        sys.modules["common"] = self.common
        self.addCleanup(lambda: sys.modules.__setitem__("common", previous) if previous else sys.modules.pop("common", None))
        self.release = load("release")
        for name in ("api", "upload_asset", "repo"):
            setattr(self.release, name, None)
        self.release.repo = lambda: "o/r"
        self.api = FakeApi()
        self.release.api = self.api
        self.release.upload_asset = self.api.upload

        class FakeResponse:
            def __init__(self, data):
                self.data = data

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return self.data

        def fake_urlopen(request, timeout=None):
            return FakeResponse(self.api.assets[int(request.full_url.rsplit("/", 1)[1])])

        original = self.release.urllib.request.urlopen
        self.release.urllib.request.urlopen = fake_urlopen
        self.addCleanup(setattr, self.release.urllib.request, "urlopen", original)
        self.api.failure = self.release.Failure

    def annotated(self, tag="v1.0.0", commit=COMMIT):
        self.api.refs[tag] = {"object": {"type": "tag", "sha": f"tag-{tag}"}}
        self.api.tag_objects[f"tag-{tag}"] = {"object": {"sha": commit}, "message": tag}
        self.api.compares[f"main...{commit}"] = {"ahead_by": 0, "behind_by": 2, "commits": []}

    def bundle(self, directory, platform, arch, tag="v1.0.0", commit=COMMIT, signed=False):
        name = self.common.artifact_name(platform, arch, tag)
        base = directory / f"release-{platform}" / platform
        base.mkdir(parents=True)
        payload = base / "payload.bin"
        payload.write_bytes(f"{platform} bytes".encode())
        archive = base / name
        archive.write_bytes(f"archive {platform}".encode())
        digest = self.common.sha256_file(payload)
        manifest = {"app": "demo", "version": tag[1:], "kind": "release", "commit": commit, "tag": tag,
                    "platform": platform, "arch": arch, "artifact": name, "signed": signed,
                    "files": [{"path": "payload.bin", "sha256": digest}]}
        (base / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        (base / "SHA256SUMS").write_text(f"{digest}  payload.bin\n", encoding="utf-8")
        return archive

    def full_bundle(self, directory, **kwargs):
        return [self.bundle(directory, entry["platform"], entry["architectures"][0], **kwargs) for entry in PROFILE["platforms"]]

    # --- check ---

    def test_check_rejects_bad_format(self):
        with self.assertRaises(self.release.Failure):
            self.release.check("v1.2")

    def test_check_rejects_lightweight_tag(self):
        self.api.refs["v1.0.0"] = {"object": {"type": "commit", "sha": COMMIT}}
        with self.assertRaises(self.release.Failure) as error:
            self.release.check("v1.0.0")
        self.assertIn("не аннотированный", str(error.exception))

    def test_check_accepts_reference_list(self):
        # Gitea отдаёт /git/refs/tags/<тег> списком ссылок
        self.annotated()
        self.api.refs["v1.0.0"] = [{"ref": "refs/tags/v1.0.0", **self.api.refs["v1.0.0"]}]
        self.assertEqual(self.release.check("v1.0.0")["commit"], COMMIT)

    def test_check_rejects_reference_list_without_exact_tag(self):
        self.annotated()
        self.api.refs["v1.0.0"] = [{"ref": "refs/tags/v1.0.0-rc.1", "object": {"type": "tag", "sha": "tag-rc"}}]
        with self.assertRaises(self.release.Failure) as error:
            self.release.check("v1.0.0")
        self.assertIn("не найден", str(error.exception))

    def test_check_rejects_commit_outside_main(self):
        self.annotated()
        self.api.compares[f"main...{COMMIT}"] = {"ahead_by": 3, "commits": []}
        with self.assertRaises(self.release.Failure) as error:
            self.release.check("v1.0.0")
        self.assertIn("не принадлежит main", str(error.exception))

    def test_check_compares_versions_numerically(self):
        self.annotated("v1.9.0")
        self.api.tags = ["v1.10.0"]
        with self.assertRaises(self.release.Failure) as error:
            self.release.check("v1.9.0")
        self.assertIn("v1.10.0", str(error.exception))

    def test_check_allows_rerun_of_latest_tag(self):
        self.annotated("v1.2.0")
        self.api.tags = ["v1.2.0", "v1.1.0"]
        self.assertEqual(self.release.check("v1.2.0")["previous"], "v1.1.0")

    # --- notes ---

    def test_notes_first_release_covers_whole_history(self):
        self.api.commits = [
            {"sha": "a1", "parents": [], "commit": {"message": "feat: первый коммит"}},
            {"sha": "b2", "parents": [{"sha": "a1"}], "commit": {"message": "fix: исправление"}},
            {"sha": "c3", "parents": [{"sha": "b2"}, {"sha": "x"}], "commit": {"message": "Merge pull request #1"}},
            {"sha": "d4", "parents": [{"sha": "b2"}], "commit": {"message": "правка без типа"}},
        ]
        text = self.release.notes("v1.0.0")
        self.assertIn("Первый релиз", text)
        self.assertIn("- feat: первый коммит (a1)", text)
        self.assertIn("- fix: исправление (b2)", text)
        self.assertNotIn("Merge pull request", text)
        self.assertIn("### Прочее", text)
        self.assertIn("правка без типа", text)

    def test_notes_subsequent_range_uses_compare(self):
        self.api.tags = ["v1.0.0"]
        self.api.compares["v1.0.0...v1.1.0"] = {"commits": [
            {"sha": "e5", "parents": [{"sha": "a"}], "commit": {"message": "perf: ускорение"}},
            {"sha": "f6", "parents": [{"sha": "e5"}, {"sha": "b"}], "commit": {"message": "Merge pull request #2"}},
        ]}
        text = self.release.notes("v1.1.0")
        self.assertIn("Изменения с v1.0.0", text)
        self.assertIn("### Производительность", text)
        self.assertNotIn("Merge pull request", text)

    # --- publish ---

    def test_publish_requires_every_platform(self):
        self.annotated()
        directory = self.base / "dist"
        self.bundle(directory, "linux", "x86_64")
        with self.assertRaises(self.release.Failure) as error:
            self.release.publish("v1.0.0", directory)
        self.assertIn("нет артефактов релиза", str(error.exception))

    def test_publish_uploads_artifacts_manifests_and_sums(self):
        self.annotated()
        directory = self.base / "dist"
        self.full_bundle(directory)
        result = self.release.publish("v1.0.0", directory)
        names = [name for name, _ in self.api.uploaded]
        self.assertEqual(result["release"], 100)
        self.assertIn("demo-linux-x86_64-v1.0.0-release.tar.gz", names)
        self.assertIn("demo-windows-x86_64-v1.0.0-release.zip", names)
        self.assertIn("demo-android-arm64-v1.0.0-release.apk", names)
        self.assertEqual(len([name for name in names if name.startswith("manifest-")]), 3)
        self.assertEqual(names[-1], "SHA256SUMS")
        self.assertIn(("POST", "/repos/o/r/releases"), self.api.calls)
        sums = dict(self.api.uploaded)["SHA256SUMS"]
        self.assertEqual(len(sums), 64)

    def test_publish_finds_archive_outside_manifest_directory(self):
        # раскладка workflow: dist/<архив> и dist/<платформа>/manifest.json (у iOS манифест внутри .app)
        self.annotated()
        with tempfile.TemporaryDirectory() as out:
            directory = Path(out)
            for entry in PROFILE["platforms"]:
                platform_name, arch = entry["platform"], entry["architectures"][0]
                name = self.common.artifact_name(platform_name, arch, "v1.0.0")
                base = directory / f"release-{platform_name}" / "dist" / platform_name
                base.mkdir(parents=True)
                (base / "payload.bin").write_bytes(f"{platform_name} bytes".encode())
                (directory / f"release-{platform_name}" / "dist" / name).write_bytes(f"archive {platform_name}".encode())
                digest = self.common.sha256_file(base / "payload.bin")
                manifest = {"app": "demo", "version": "1.0.0", "kind": "release", "commit": COMMIT, "tag": "v1.0.0",
                            "platform": platform_name, "arch": arch, "artifact": name, "signed": False,
                            "files": [{"path": "payload.bin", "sha256": digest}]}
                (base / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
                (base / "SHA256SUMS").write_text(f"{digest}  payload.bin\n", encoding="utf-8")
            data = self.release.publish("v1.0.0", directory)
            self.assertEqual(len(data["assets"]), 2 * len(PROFILE["platforms"]) + 1)

    def test_publish_rejects_foreign_commit_and_signed_manifest(self):
        self.annotated()
        directory = self.base / "dist"
        self.full_bundle(directory, commit="deadbeef")
        with self.assertRaises(self.release.Failure) as error:
            self.release.publish("v1.0.0", directory)
        self.assertIn("не совпадает с тегом", str(error.exception))
        other = self.base / "dist2"
        self.full_bundle(other, signed=True)
        with self.assertRaises(self.release.Failure) as error:
            self.release.publish("v1.0.0", other)
        self.assertIn("signed: false", str(error.exception))

    def test_publish_updates_existing_release_and_removes_old_assets(self):
        self.annotated()
        self.api.releases["v1.0.0"] = {"id": 100, "assets": [{"id": 5, "name": "old"}]}
        directory = self.base / "dist"
        self.full_bundle(directory)
        self.release.publish("v1.0.0", directory)
        self.assertIn(("PATCH", "/repos/o/r/releases/100"), self.api.calls)
        self.assertIn(("DELETE", "/repos/o/r/releases/100/assets/5"), self.api.calls)

    # --- verify и fetch ---

    def test_verify_downloads_and_checks_assets(self):
        self.annotated()
        files = {"demo-linux-x86_64-v1.0.0-release.tar.gz": b"linux", "demo-windows-x86_64-v1.0.0-release.zip": b"win",
                 "demo-android-arm64-v1.0.0-release.apk": b"apk"}
        sums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in files.items())
        assets, ids = [], {}
        for index, (name, data) in enumerate({**files, "SHA256SUMS": sums.encode()}.items(), start=1):
            ids[name] = index
            assets.append({"id": index, "name": name})
            self.api.assets[index] = data
        manifest = json.dumps({"commit": COMMIT, "signed": False}).encode()
        for index, platform in enumerate(("linux", "windows", "android"), start=10):
            assets.append({"id": index, "name": f"manifest-{platform}-x86_64.json" if platform != "android" else "manifest-android-aarch64.json"})
            self.api.assets[index] = manifest
        self.api.releases["v1.0.0"] = {"id": 100, "assets": assets, "html_url": "https://gitea.example.com/o/r/releases/tag/v1.0.0"}
        result = self.release.verify("v1.0.0")
        self.assertEqual(result["commit"], COMMIT)
        self.api.assets[ids["demo-linux-x86_64-v1.0.0-release.tar.gz"]] = b"tampered"
        with self.assertRaises(self.release.Failure):
            self.release.verify("v1.0.0")

    def test_fetch_verifies_checksum_and_extracts(self):
        archive = self.base / "src.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            payload = self.base / "payload.txt"
            payload.write_text("data", encoding="utf-8")
            bundle.add(payload, arcname="payload.txt")
        data = archive.read_bytes()
        name = "demo-linux-x86_64-v1.0.0-release.tar.gz"
        self.api.assets = {1: data, 2: f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()}
        self.api.releases["v1.0.0"] = {"id": 100, "assets": [{"id": 1, "name": name}, {"id": 2, "name": "SHA256SUMS"}]}
        result = self.release.fetch("v1.0.0", "linux", self.base / "out")
        self.assertEqual(result["version"], "1.0.0")
        self.assertTrue((Path(result["dir"]) / "payload.txt").is_file())
        self.api.assets[2] = b"0" * 64 + f"  {name}\n".encode()
        with self.assertRaises(self.release.Failure):
            self.release.fetch("v1.0.0", "linux", self.base / "out2")

    def test_safe_extract_reads_apk_as_zip(self):
        archive = self.base / "app.apk"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("AndroidManifest.xml", "<manifest/>")
        target = self.base / "apk"
        target.mkdir()
        self.release.safe_extract(archive, target)
        self.assertTrue((target / "AndroidManifest.xml").is_file())

    def test_safe_extract_rejects_path_traversal(self):
        archive = self.base / "evil.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("../evil.txt", "x")
        with self.assertRaises(self.release.Failure):
            self.release.safe_extract(archive, self.base / "target")


if __name__ == "__main__":
    unittest.main()
