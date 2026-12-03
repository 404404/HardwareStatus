import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
EXPECTED = (
    "'busybox>=1.37.0-r32' \\",
    "'busybox-binsh>=1.37.0-r32' \\",
    "'ssl_client>=1.37.0-r32' \\",
)


class BusyBoxSecurityFloorTests(unittest.TestCase):
    def test_server_and_client_install_the_fixed_busybox_security_floor(self):
        for name in ("Dockerfile.server", "Dockerfile.client"):
            with self.subTest(dockerfile=name):
                lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
                upgrade = next(
                    index for index, line in enumerate(lines)
                    if "apk add --no-cache --upgrade" in line
                )
                self.assertEqual(tuple(line.strip() for line in lines[upgrade + 3:upgrade + 6]), EXPECTED)
                self.assertNotIn("/edge/", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
