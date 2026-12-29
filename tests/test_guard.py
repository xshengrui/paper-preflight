import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from paper_preflight.cite.check import Crossref, check
from paper_preflight.cite.cli import main, make_report, markdown
from paper_preflight.cite.inputs import parse

ROOT = Path(__file__).resolve().parents[1] / "examples"


def demo(ext="txt"):
    return parse((ROOT / ("demo." + ext)).read_text(encoding="utf8"))


FIX = json.loads((ROOT / "crossref.json").read_text(encoding="utf8"))
D = "10.1038/nature14539"


class Guard(unittest.TestCase):
    def setUp(self):
        self.client = Crossref(fixture=FIX)

    def test_formats(self):
        for ext in ("bib", "tsv", "txt"):
            with self.subTest(ext=ext):
                r = make_report(demo(ext), self.client)
                self.assertEqual(
                    r["counts"],
                    {
                        "invalid": 1,
                        "mismatch": 1,
                        "ambiguous": 0,
                        "review": 7,
                        "unverified": 0,
                    },
                )
                self.assertEqual(r["lookups"], 8)
                self.assertEqual(len(r["checklist"]), 7)
                self.assertEqual(r["results"][0]["candidate"], D)
                self.assertEqual(
                    set(r["results"][1]["conflicts"]),
                    {"title", "author", "year", "journal"},
                )
                self.assertEqual(markdown(r).count("- [ ]"), 28)

    def test_braces(self):
        row = parse(
            '@article(k,author="LeCun, Yann and Others",year=2015,title={{Deep} learning},journal={Nature},url={https://doi.org/10.1038/NATURE14539})'
        )[0]
        self.assertEqual(check(row, self.client)["status"], "review")

    def test_pasted(self):
        row = parse(
            "Yann LeCun (2015). Deep learning. Nature. https://doi.org/" + D + "."
        )[0]
        self.assertEqual(check(row, self.client)["status"], "review")

    def test_opaque(self):
        r = check(parse("Some article (" + D + ").")[0], self.client)
        self.assertEqual(len(r["missing"]), 4)
        self.assertEqual(r["http"], 200)
        self.assertEqual(r["status"], "unverified")

    def test_bad_input(self):
        for line in [
            "",
            "x|y",
            "doi\tyear\n1",
            "@article{k,title={T}",
            D + " " + D,
            "@string{foo={abc}}",
        ]:
            with self.assertRaises(ValueError):
                parse(line)

    def test_no_doi(self):
        row = parse("@misc{k,url={https://example.org/article}}")[0]
        self.assertEqual(check(row, self.client)["status"], "unverified")
        self.assertEqual(
            check(parse("No DOI listed")[0], self.client)["status"], "unverified"
        )
        self.assertFalse(self.client.cache)

    def test_unseen(self):
        self.assertEqual(
            check(parse("10.9999/unknown")[0], self.client)["status"], "unverified"
        )

    def test_invalid(self):
        self.assertEqual(
            check(parse("a|b|c|d|bad")[0], self.client)["status"], "invalid"
        )

    def test_no_automatic_repair(self):
        r = check(demo()[0], Crossref(fixture={D + ".pdf": 404}))
        self.assertNotIn("candidate", r)

    def test_pdf_can_be_valid(self):
        row = demo()[0]
        response = dict(FIX[D], DOI=D + ".pdf")
        self.assertEqual(
            check(row, Crossref(fixture={D + ".pdf": response}))["status"], "review"
        )

    def test_missing_metadata(self):
        for data in [dict(FIX[D], author=[]), {}, dict(FIX[D], DOI="wrong")]:
            self.assertEqual(
                check(demo()[-1], Crossref(fixture={D: data}))["status"], "unverified"
            )

    def test_escaping(self):
        row = dict(demo()[-1], label="<tag>|[x]")
        md = markdown(make_report([row], self.client))
        self.assertNotIn("<tag>", md)
        self.assertIn(r"\|\[x\]", md)

    def test_cli(self):
        with (
            TemporaryDirectory() as temp,
            patch("sys.stdin", io.StringIO((ROOT / "demo.txt").read_text())),
            patch("http.client.HTTPSConnection", side_effect=AssertionError),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            md = Path(temp) / "report.md"
            js = Path(temp) / "report.json"
            self.assertEqual(
                main(
                    [
                        "-",
                        "--offline-fixture",
                        str(ROOT / "crossref.json"),
                        "-m",
                        str(md),
                        "-j",
                        str(js),
                        "--strict",
                    ]
                ),
                1,
            )
            self.assertIn("checklist", md.read_text(encoding="utf8"))
            self.assertEqual(
                json.loads(js.read_text(encoding="utf8"))["mode"], "offline"
            )

    def test_bad_args(self):
        for args in [
            ["--mailto", "bad"],
            ["--timeout", "nan"],
            ["a", "-m", "a"],
            ["--format", "bib", "--input-format", "tsv"],
            ["--out", "duplicate", "--json", "duplicate"],
            ["--online", "--offline-fixture", "missing.json"],
        ]:
            with (
                self.subTest(args=args),
                patch("sys.stdin", io.StringIO()) as stdin,
                patch.object(
                    stdin, "read", side_effect=AssertionError("read before validation")
                ),
                self.assertRaises(SystemExit) as failure,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                main(args)
            self.assertEqual(failure.exception.code, 2)


class Transport(unittest.TestCase):
    def setUp(self):
        self.client = Crossref("test+tag@example.org")
        self.conn = self.client.connection = Mock()
        patcher = patch("time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_retry_dedup_and_contact(self):
        response = Mock(status=200)
        response.read.return_value = json.dumps({"message": FIX[D]}).encode()
        self.conn.getresponse.side_effect = [
            Mock(status=429, read=lambda n: b"", getheader=lambda _: "3"),
            response,
        ]
        make_report([demo()[-1], demo()[1]], self.client)
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertGreater(self.sleep.call_args.args[0], 2.8)
        call = self.conn.request.call_args
        self.assertIn("mailto=test%2Btag%40example.org", call.args[1])
        self.assertIn(
            "mailto:test+tag@example.org", call.kwargs["headers"]["User-Agent"]
        )

    def test_long_retry(self):
        self.conn.getresponse.return_value = Mock(
            status=429, read=lambda n: b"", getheader=lambda _: "3600"
        )
        for row in demo()[:2]:
            self.assertEqual(check(row, self.client)["status"], "unverified")
        self.assertEqual(self.conn.request.call_count, 1)

    def test_timeout(self):
        self.conn.request.side_effect = TimeoutError()
        self.assertEqual(check(demo()[1], self.client)["status"], "unverified")
        self.assertEqual(self.conn.request.call_count, 3)

    def test_broken_json(self):
        self.conn.getresponse.return_value = Mock(status=200, read=lambda n: b"bad")
        self.assertEqual(check(demo()[1], self.client)["status"], "unverified")

    def test_server_failure(self):
        self.conn.getresponse.return_value = Mock(
            status=503, read=lambda n: b"", getheader=lambda _: None
        )
        self.assertEqual(check(demo()[1], self.client)["status"], "unverified")
        self.assertEqual(self.conn.request.call_count, 3)


@unittest.skipUnless(
    os.getenv("CITEGUARD_LIVE") == "1", "Opt in to live Crossref queries"
)
class Live(unittest.TestCase):
    def test_registry(self):
        client = Crossref()
        self.addCleanup(client.close)
        report = make_report(demo(), client)
        self.assertEqual(report["results"][0]["http"], 404)
        self.assertEqual(report["results"][0]["candidate"], D)
        self.assertEqual(report["results"][1]["http"], 200)
        self.assertEqual(len(report["results"][1]["conflicts"]), 4)
        self.assertEqual(
            report["checklist"], make_report(demo(), Crossref(fixture=FIX))["checklist"]
        )
