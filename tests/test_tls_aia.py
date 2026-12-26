"""중간 인증서를 빼먹은 사이트(AIA로 채우기)와 반도체 기록의 '다시 해 볼 만함' 종료 코드."""
import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import AuthorityInformationAccessOID, NameOID

from terminal import sources as S


def _cert(name, key, issuer_name, issuer_key, ca, aia=None):
    now = dt.datetime.now(dt.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
         .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer_name)]))
         .public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=30))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if aia:
        b = b.add_extension(x509.AuthorityInformationAccess([x509.AccessDescription(
            AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier(aia))]), critical=False)
    return b.sign(issuer_key, hashes.SHA256())


class AiaTest(unittest.TestCase):
    def setUp(self):
        k = lambda: ec.generate_private_key(ec.SECP256R1())
        self.root_key, self.mid_key, self.leaf_key, self.fake_key = k(), k(), k(), k()
        self.root = _cert("Test Root", self.root_key, "Test Root", self.root_key, True)
        self.mid = _cert("Test Mid", self.mid_key, "Test Root", self.root_key, True)
        self.leaf = _cert("feed.example", self.leaf_key, "Test Mid", self.mid_key, False, aia="http://ca.example/mid.cer")
        self.tmp = tempfile.TemporaryDirectory()
        self.bundle = Path(self.tmp.name) / "roots.pem"
        self.bundle.write_bytes(self.root.public_bytes(serialization.Encoding.PEM))
        self.addCleanup(self.tmp.cleanup)

    def run_aia(self, served):
        resp = MagicMock(content=served.public_bytes(serialization.Encoding.DER))
        with patch("ssl.get_server_certificate", return_value=self.leaf.public_bytes(serialization.Encoding.PEM).decode()), \
                patch("certifi.where", return_value=str(self.bundle)), \
                patch.object(S.requests, "get", return_value=resp) as get:
            path = S._aia_bundle("feed.example")
        get.assert_called_once_with("http://ca.example/mid.cer", timeout=10)
        return path

    def test_real_intermediate_signed_by_a_trusted_root_is_added(self):
        path = self.run_aia(self.mid)
        self.addCleanup(os.remove, path)
        pem = Path(path).read_bytes()
        self.assertTrue(pem.startswith(self.bundle.read_bytes()))  # 원래 믿는 묶음은 그대로
        self.assertIn(self.mid.public_bytes(serialization.Encoding.PEM), pem)

    def test_fake_intermediate_not_signed_by_a_trusted_root_is_refused(self):
        fake = _cert("Test Mid", self.mid_key, "Test Root", self.fake_key, True)  # 같은 이름, 믿지 않는 서명
        self.assertIsNone(self.run_aia(fake))

    def test_get_tls_retries_with_the_bundle_only_for_a_missing_issuer(self):
        err = requests.exceptions.SSLError("certificate verify failed: unable to get local issuer certificate")
        ok = MagicMock(status_code=200)
        with patch.dict(S._AIA, clear=True), patch.object(S._S, "get", side_effect=[err, ok, ok]) as get, \
                patch.object(S, "_aia_bundle", return_value="/tmp/b.pem") as aia:
            self.assertIs(S.get_tls("https://feed.example/rss", timeout=3), ok)
            self.assertIs(S.get_tls("https://feed.example/rss", timeout=3), ok)  # 다음부턴 처음부터 그 묶음으로
        self.assertEqual(aia.call_count, 1)
        self.assertEqual([c.kwargs.get("verify") for c in get.call_args_list], [None, "/tmp/b.pem", "/tmp/b.pem"])
        other = requests.exceptions.SSLError("certificate has expired")
        with patch.dict(S._AIA, clear=True), patch.object(S._S, "get", side_effect=other), \
                patch.object(S, "_aia_bundle") as aia:
            with self.assertRaises(requests.exceptions.SSLError):
                S.get_tls("https://feed.example/rss")  # 만료 등 다른 인증서 오류는 그대로 실패
        aia.assert_not_called()


class SemiDailyTryAgainTest(unittest.TestCase):
    def run_main(self, key):
        from terminal import semi_daily as D
        env = {"ECOS_KEY": key} if key else {}
        with tempfile.TemporaryDirectory() as out, patch.dict(os.environ, env, clear=False), \
                patch.object(D.M, "build", return_value=([], [])), \
                patch.object(D.M, "semis", return_value={"markets": [{"groups": [{"key": "price"}]}]}), \
                patch("sys.argv", ["semi_daily", "--skip-without-cycle", "--out", out]):
            if not key:
                os.environ.pop("ECOS_KEY", None)
            return D.main(), list(Path(out).iterdir())

    def test_missing_cycle_with_a_key_asks_the_workflow_to_try_again(self):
        self.assertEqual(self.run_main("k"), (75, []))

    def test_missing_cycle_without_a_key_only_warns(self):
        self.assertEqual(self.run_main(""), (0, []))


if __name__ == "__main__":
    unittest.main()
