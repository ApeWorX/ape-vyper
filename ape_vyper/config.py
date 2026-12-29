from ape.api import PluginConfig
from ape.utils import pragma_str_to_specifier_set
from packaging.specifiers import SpecifierSet
from pydantic import field_serializer, field_validator, model_validator

VYPER_04_OUTPUT_FORMAT = [
    "bytecode",
    "bytecode_runtime",
    "abi",
    "source_map",
    "userdoc",
    "devdoc",
    "ast",
]


class VyperConfig(PluginConfig):
    version: SpecifierSet | None = None
    """
    Configure a version to use for all files,
    regardless of pragma.
    """

    evm_version: str | None = None
    """
    The evm-version or hard-fork name.
    """

    import_remapping: list["Remapping"] = []
    """
    Configuration of an import name mapped to a dependency listing.
    To use a specific version of a dependency, specify using ``@`` symbol.

    Usage example::

        vyper:
          import_remapping:
            - "dep_a=dependency_a@0.1.1"
            - "dep_b=dependency"  # Uses only version. Will raise if more than 1.

    """

    enable_decimals: bool | None = None
    """
    On Vyper 0.4, to use decimal types, you must enable it.
    Defaults to ``None`` to avoid misleading that ``False``
    means you cannot use decimals on a lower version.
    """

    output_format: list[str] | None = None

    artifact_base_url: str | None = None
    """
    Base URL of an alternative Vyper artifact registry, such as JFrog Artifactory
    or Sonatype Nexus. When set, compiler binaries are downloaded from this mirror
    instead of GitHub releases.

    The mirror must host one folder per official Vyper release tag, using the same
    asset file names as the matching GitHub release. Because those names include a
    commit hash, each version-tag folder must allow directory listing. Version
    discovery lists the base URL through the mirror's HTML directory index and is
    best-effort: if the mirror is not browsable, ``vvm`` raises a descriptive
    error. Installing a specific version still works when only that version
    folder can be listed.

    When this setting is omitted, ``vvm`` still honors the
    ``VVM_ARTIFACT_BASE_URL`` environment variable. This config value takes
    precedence over the environment variable. Trailing slashes are ignored.
    """

    @field_validator("version", mode="before")
    def validate_version(cls, value):
        return pragma_str_to_specifier_set(value) if isinstance(value, str) else value

    @field_validator("artifact_base_url", mode="before")
    def validate_artifact_base_url(cls, value):
        if value is None:
            return None

        if isinstance(value, str):
            stripped = value.strip().rstrip("/")
            return stripped or None

        return value

    @field_serializer("version")
    def serialize_version(self, value: SpecifierSet | None, _info) -> str | None:
        if version := value:
            return str(version)

        return None


class Remapping(PluginConfig):
    key: str
    dependency_name: str
    dependency_version: str | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_str(cls, value):
        if isinstance(value, str):
            parts = value.split("=")
            key = parts[0].strip()
            value = parts[1].strip()
            if "@" in value:
                value_parts = value.split("@")
                dep_name = value_parts[0].strip()
                dep_version = value_parts[1].strip()
            else:
                dep_name = value
                dep_version = None

            return {"key": key, "dependency_name": dep_name, "dependency_version": dep_version}

        return value

    def __str__(self) -> str:
        value = self.dependency_name
        if _version := self.dependency_version:
            value = f"{value}@{_version}"

        return f"{self.key}={value}"
