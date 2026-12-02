"""Contract checks for modules copied into the HardwareStatus 3.0 Client image."""

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "Dockerfile.client"
REMOVED_STDLIB_MODULES = {
    "asynchat", "asyncore", "cgi", "imghdr", "imp", "lib2to3",
    "ossaudiodev", "pipes", "smtpd", "sndhdr", "telnetlib",
}


def client_runtime_sources():
    sources = []
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[0] == "COPY":
            source = fields[1]
            if source.endswith(".py") and source.startswith(("clients/", "scripts/")):
                sources.append(ROOT / source)
    return sources


class Python314RuntimeCompatibilityTests(unittest.TestCase):
    def test_client_image_uses_supported_alpine_and_python_lines(self):
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf", dockerfile)
        self.assertIn("python3 py3-psutil py3-yaml", dockerfile)
        self.assertIn("sys.version_info[:2] == (3, 14)", dockerfile)

    def test_every_client_runtime_source_parses_and_avoids_removed_stdlib(self):
        sources = client_runtime_sources()
        self.assertTrue(sources, "Dockerfile.client runtime sources were not discovered")
        for source in sources:
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(alias.name.split(".", 1)[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module.split(".", 1)[0])
            with self.subTest(source=source.relative_to(ROOT)):
                self.assertFalse(imports & REMOVED_STDLIB_MODULES)

    def test_required_runtime_commands_and_trust_packages_are_explicit(self):
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        for package in (
            "ca-certificates", "python3", "py3-psutil", "py3-yaml",
            "iproute2", "procps", "smartmontools", "util-linux", "openssh-client-default",
        ):
            with self.subTest(package=package):
                self.assertIn(package, dockerfile)


if __name__ == "__main__":
    unittest.main()
