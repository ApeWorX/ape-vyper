import inspect
import json

import ape
import pytest
import vvm  # type: ignore
import vvm.install as vvm_install  # type: ignore
from packaging.version import Version

from ape_vyper._cli import cli
from ape_vyper._utils import exact_pinned_version, install_vyper
from ape_vyper.config import VyperConfig
from ape_vyper.exceptions import VyperInstallError

BASE_URL = "https://artifacts.example/vyper"
ASSET_HASH = "e9db8d9f"


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: object | None = None,
        content: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self.headers = headers or {}
        if isinstance(payload, (dict, list)):
            self.text = json.dumps(payload)
        elif isinstance(payload, str):
            self.text = payload
        else:
            self.text = content.decode("utf-8", "replace") if content else ""

    def json(self) -> object:
        if isinstance(self._payload, (dict, list)):
            return self._payload
        return json.loads(self.text)

    def iter_content(self, chunk_size=None, decode_unicode=False):
        yield self.content


def _os_asset(version: str, commit: str | None = ASSET_HASH) -> str:
    os_name = vvm_install._get_os_name()
    suffix = f"{os_name}.exe" if os_name == "windows" else os_name
    if commit:
        return f"vyper.{version}+commit.{commit}.{suffix}"
    return f"vyper.{version}.{suffix}"


def _html_listing(*names: str) -> str:
    links = "\n".join(f'<a href="{name}">{name}</a>' for name in names)
    return f"<html><body>{links}</body></html>"


def _mirror_get_factory(listings, downloads, requested):
    def fake_get(url, headers=None, stream=False):
        requested.append(url)
        if url in listings:
            payload = listings[url]
            if isinstance(payload, int):
                return FakeResponse(status_code=payload, payload="")
            return FakeResponse(payload=payload)
        if url in downloads:
            content = downloads[url]
            return FakeResponse(
                content=content,
                headers={"content-length": str(len(content))},
            )
        raise AssertionError(f"unexpected URL {url}")

    return fake_get


@pytest.fixture(autouse=True)
def reset_vvm_listing_cache(monkeypatch):
    monkeypatch.setattr(vvm_install, "_installable_vyper_versions", {})
    monkeypatch.delenv("VVM_ARTIFACT_BASE_URL", raising=False)
    monkeypatch.delenv("VVM_BASE_URL", raising=False)
    yield
    vvm_install._installable_vyper_versions = {}


@pytest.fixture
def skip_vyper_validation(monkeypatch):
    real_install = vvm.install_vyper

    def _install(*args, **kwargs):
        kwargs["validate"] = False
        parameters = inspect.signature(real_install).parameters
        if "artifact_base_url" in kwargs and "artifact_base_url" not in parameters:
            kwargs["base_url"] = kwargs.pop("artifact_base_url")
        return real_install(*args, **kwargs)

    monkeypatch.setattr(vvm, "install_vyper", _install)
    monkeypatch.setattr(vvm_install, "install_vyper", _install)
    monkeypatch.setattr("ape_vyper._utils.vvm.install_vyper", _install)
    monkeypatch.setattr("ape_vyper._cli.install_vyper", _install)


@pytest.fixture
def isolated_compiler_versions(compiler, monkeypatch, temp_vvm_path):
    monkeypatch.setattr(
        type(compiler),
        "installed_versions",
        property(lambda _: vvm.get_installed_vyper_versions()),
    )
    return temp_vvm_path


def _write_contract(tmp_path, name: str, source: str):
    contracts = tmp_path / "contracts"
    contracts.mkdir(exist_ok=True)
    path = contracts / name
    path.write_text(source, encoding="utf8")
    return path


def test_artifact_base_url_defaults_to_none():
    assert VyperConfig().artifact_base_url is None


def test_artifact_base_url_strips_trailing_slash():
    config = VyperConfig(artifact_base_url="https://artifacts.example/vyper/")
    assert config.artifact_base_url == BASE_URL


def test_exact_pinned_version_from_pragma_and_config():
    from ape_vyper._utils import get_version_pragma_spec

    assert exact_pinned_version(get_version_pragma_spec("# pragma version 0.3.10")) == Version(
        "0.3.10"
    )
    assert exact_pinned_version(VyperConfig(version="0.3.7").version) == Version("0.3.7")
    assert exact_pinned_version(get_version_pragma_spec("# pragma version ^0.3.8")) is None
    assert exact_pinned_version(VyperConfig(version=">=0.3.7").version) is None


def test_default_listing_does_not_pass_artifact_base_url(compiler, mocker):
    spy = mocker.patch(
        "ape_vyper.compiler.api.vvm.get_installable_vyper_versions",
        return_value=[Version("0.4.3")],
    )
    compiler.available_versions
    spy.assert_called_once()
    assert "artifact_base_url" not in spy.call_args.kwargs
    assert "base_url" not in spy.call_args.kwargs


def test_available_versions_passes_configured_artifact_base_url(compiler, project, mocker):
    spy = mocker.patch(
        "ape_vyper.compiler.api.vvm.get_installable_vyper_versions",
        return_value=[Version("0.3.10")],
    )
    with project.temp_config(vyper={"artifact_base_url": f"{BASE_URL}/"}):
        assert compiler.available_versions == [Version("0.3.10")]

    spy.assert_called()
    assert spy.call_args.kwargs["artifact_base_url"] == BASE_URL


def test_install_vyper_passes_artifact_base_url(mocker):
    spy = mocker.patch("ape_vyper._utils.vvm.install_vyper")
    install_vyper(Version("0.3.10"), artifact_base_url=f"{BASE_URL}/")
    spy.assert_called_once()
    assert spy.call_args.kwargs["artifact_base_url"] == BASE_URL


def test_default_install_does_not_pass_artifact_base_url(mocker):
    spy = mocker.patch("ape_vyper._utils.vvm.install_vyper")
    install_vyper(Version("0.3.10"))
    spy.assert_called_once()
    assert "artifact_base_url" not in spy.call_args.kwargs
    assert "base_url" not in spy.call_args.kwargs


def test_compile_install_passes_configured_artifact_base_url(
    compiler, tmp_path, mocker, isolated_compiler_versions
):
    listed = mocker.patch(
        "ape_vyper.compiler.api.vvm.get_installable_vyper_versions",
        return_value=[Version("0.3.10"), Version("0.3.9")],
    )
    installed: list[Version] = []

    def fake_install(version, show_progress=True, artifact_base_url=None, base_url=None):
        installed.append(Version(str(version)))
        assert artifact_base_url == BASE_URL or base_url == BASE_URL

    mocker.patch("ape_vyper._utils.vvm.install_vyper", side_effect=fake_install)
    monkeypatch_installed = [Version("0.3.10")]

    def installed_versions(_):
        return list(monkeypatch_installed) if installed else []

    mocker.patch.object(
        type(compiler),
        "installed_versions",
        property(installed_versions),
    )

    path = _write_contract(tmp_path, "mirror.vy", "# pragma version 0.3.10\n")
    project = ape.Project(tmp_path)
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        version_map = compiler.get_version_map([path], project=project)

    listed.assert_called()
    assert listed.call_args.kwargs["artifact_base_url"] == BASE_URL
    assert installed == [Version("0.3.10")]
    assert version_map == {Version("0.3.10"): {path}}


def test_cli_list_available_passes_configured_artifact_base_url(project, mocker, cli_runner):
    mock_available = mocker.patch("ape_vyper._cli.get_installable_vyper_versions")
    mock_available.return_value = [Version("0.3.3")]
    mocker.patch("ape_vyper._cli.get_installed_vyper_versions", return_value=[])
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        result = cli_runner.invoke(cli, ["vvm", "list", "--available"])

    assert result.exit_code == 0, result.output
    mock_available.assert_called_once_with(artifact_base_url=BASE_URL)


def test_cli_install_passes_configured_artifact_base_url(
    project, mocker, cli_runner, temp_vvm_path
):
    mock_install = mocker.patch("ape_vyper._cli.install_vyper")
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        result = cli_runner.invoke(
            cli,
            [
                "vvm",
                "install",
                "0.3.10",
                "--vvm-binary-path",
                str(temp_vvm_path),
                "--hide-progress",
            ],
        )

    assert result.exit_code == 0, result.output
    mock_install.assert_called_once()
    assert mock_install.call_args.kwargs["artifact_base_url"] == BASE_URL


def test_mirror_listing_discovers_versions(compiler, project, monkeypatch):
    linux_0310 = _os_asset("0.3.10", commit="91361694")
    linux_039 = _os_asset("0.3.9")
    listings = {
        f"{BASE_URL}/": _html_listing("v0.3.10", "v0.3.9"),
        f"{BASE_URL}/v0.3.10/": _html_listing(linux_0310),
        f"{BASE_URL}/v0.3.9/": _html_listing(linux_039),
    }
    requested: list[str] = []
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory(listings, {}, requested),
    )

    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        versions = compiler.available_versions

    assert versions == [Version("0.3.10"), Version("0.3.9")]
    assert all("api.github.com" not in url for url in requested)
    assert f"{BASE_URL}/" in requested


def test_mirror_mode_installs_best_matching_pragma_version(
    compiler,
    tmp_path,
    monkeypatch,
    isolated_compiler_versions,
    skip_vyper_validation,
):
    asset_0310 = _os_asset("0.3.10", commit="91361694")
    asset_039 = _os_asset("0.3.9")
    download_url = vvm_install._join_url(BASE_URL, "v0.3.10", asset_0310)
    listings = {
        f"{BASE_URL}/": _html_listing("v0.3.10", "v0.3.9"),
        f"{BASE_URL}/v0.3.10/": _html_listing(asset_0310),
        f"{BASE_URL}/v0.3.9/": _html_listing(asset_039),
    }
    requested: list[str] = []
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory(listings, {download_url: b"mirror-binary"}, requested),
    )

    path = _write_contract(tmp_path, "ranged.vy", "# pragma version >=0.3.9,<0.4.0\n")
    project = ape.Project(tmp_path)
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        version_map = compiler.get_version_map([path], project=project)

    assert version_map == {Version("0.3.10"): {path}}
    assert download_url in requested
    assert all("github.com" not in url for url in requested)
    binary = isolated_compiler_versions / "vyper-0.3.10"
    assert binary.read_bytes() == b"mirror-binary"


def test_exact_pragma_installs_when_base_listing_fails(
    compiler,
    tmp_path,
    monkeypatch,
    isolated_compiler_versions,
    skip_vyper_validation,
):
    asset = _os_asset("0.3.10", commit="91361694")
    download_url = vvm_install._join_url(BASE_URL, "v0.3.10", asset)
    listings = {
        f"{BASE_URL}/": 404,
        f"{BASE_URL}/v0.3.10/": _html_listing(asset),
    }
    requested: list[str] = []
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory(listings, {download_url: b"pinned-binary"}, requested),
    )

    path = _write_contract(tmp_path, "pinned.vy", "# pragma version 0.3.10\n")
    project = ape.Project(tmp_path)
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        version_map = compiler.get_version_map([path], project=project)

    assert version_map == {Version("0.3.10"): {path}}
    assert f"{BASE_URL}/v0.3.10/" in requested
    assert download_url in requested


def test_config_exact_version_installs_when_base_listing_fails(
    compiler,
    tmp_path,
    monkeypatch,
    isolated_compiler_versions,
    skip_vyper_validation,
):
    asset = _os_asset("0.3.7")
    download_url = vvm_install._join_url(BASE_URL, "v0.3.7", asset)
    listings = {
        f"{BASE_URL}/": 403,
        f"{BASE_URL}/v0.3.7/": _html_listing(asset),
    }
    requested: list[str] = []
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory(listings, {download_url: b"config-binary"}, requested),
    )

    path = _write_contract(tmp_path, "configured.vy", "# pragma version ^0.3.0\n")
    project = ape.Project(tmp_path)
    with project.temp_config(vyper={"artifact_base_url": BASE_URL, "version": "0.3.7"}):
        version_map = compiler.get_version_map([path], project=project)

    assert version_map == {Version("0.3.7"): {path}}
    assert download_url in requested


def test_ranged_pragma_falls_back_to_installed_when_listing_fails(
    compiler, tmp_path, monkeypatch, isolated_compiler_versions
):
    listings = {f"{BASE_URL}/": 404}
    requested: list[str] = []
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory(listings, {}, requested),
    )
    monkeypatch.setattr(
        type(compiler),
        "installed_versions",
        property(lambda _: [Version("0.3.10"), Version("0.3.9")]),
    )

    path = _write_contract(tmp_path, "ranged.vy", "# pragma version >=0.3.9,<0.4.0\n")
    project = ape.Project(tmp_path)
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        version_map = compiler.get_version_map([path], project=project)

    assert version_map == {Version("0.3.10"): {path}}


def test_ranged_pragma_listing_failure_raises_clear_error(
    compiler, tmp_path, monkeypatch, isolated_compiler_versions
):
    listings = {f"{BASE_URL}/": 404}
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory(listings, {}, []),
    )

    path = _write_contract(tmp_path, "ranged.vy", "# pragma version >=0.3.9,<0.4.0\n")
    project = ape.Project(tmp_path)
    with (
        project.temp_config(vyper={"artifact_base_url": BASE_URL}),
        pytest.raises(VyperInstallError, match="browsable HTML directory index"),
    ):
        compiler.get_version_map([path], project=project)


def test_no_pragma_uses_installed_version_when_listing_fails(
    compiler, tmp_path, monkeypatch, isolated_compiler_versions
):
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory({f"{BASE_URL}/": 404}, {}, []),
    )
    monkeypatch.setattr(
        type(compiler),
        "installed_versions",
        property(lambda _: [Version("0.4.1")]),
    )

    path = _write_contract(tmp_path, "nopragma.vy", "@external\ndef foo():\n    pass\n")
    project = ape.Project(tmp_path)
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        version_map = compiler.get_version_map([path], project=project)

    assert version_map == {Version("0.4.1"): {path}}


def test_no_pragma_listing_failure_without_installed_raises(
    compiler, tmp_path, monkeypatch, isolated_compiler_versions
):
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory({f"{BASE_URL}/": 404}, {}, []),
    )

    path = _write_contract(tmp_path, "nopragma.vy", "@external\ndef foo():\n    pass\n")
    project = ape.Project(tmp_path)
    with (
        project.temp_config(vyper={"artifact_base_url": BASE_URL}),
        pytest.raises(VyperInstallError, match="could not be listed"),
    ):
        compiler.get_version_map([path], project=project)


def test_cli_list_available_listing_failure_is_clear(project, monkeypatch, cli_runner):
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory({f"{BASE_URL}/": 404}, {}, []),
    )
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        result = cli_runner.invoke(cli, ["vvm", "list", "--available"])

    assert result.exit_code != 0
    assert "browsable HTML directory index" in result.output


def test_get_versions_falls_back_to_exact_pragma_when_listing_fails(
    compiler, project, tmp_path, monkeypatch, isolated_compiler_versions
):
    monkeypatch.setattr(
        vvm_install.SESSION,
        "get",
        _mirror_get_factory({f"{BASE_URL}/": 404}, {}, []),
    )

    path = tmp_path / "pinned.vy"
    path.write_text("# pragma version 0.3.10\n", encoding="utf8")
    with project.temp_config(vyper={"artifact_base_url": BASE_URL}):
        versions = compiler.get_versions([path])

    assert versions == {"0.3.10"}
