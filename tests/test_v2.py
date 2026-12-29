"""Behavioral contracts for parsers, source boundaries, CLI, Skill and saved run."""

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from paper_preflight.cite.bibtex import decode
from paper_preflight.cite.check import check
from paper_preflight.cite.cli import main, make_report, markdown
from paper_preflight.cite.inputs import parse, surname
from paper_preflight.cite.sources import Registry, atom, openalex
from paper_preflight.cite.venues import GROUPS, venue

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
BIB = EX / "benchmark_30.bib"
FIX = EX / "benchmark_30.json"


def load(p):
    return json.loads(p.read_text(encoding="utf8"))


ROWS = parse(BIB.read_text(encoding="utf8"))
BY_KEY = {row["label"]: row for row in ROWS}
PRE = "1706.03762v1"


def feed(ident=PRE):
    return f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/{ident}</id><published>2017-06-12T17:57:34Z</published>
<updated>2023-01-01T14:30:00Z</updated><title>Attention Is
 All You Need</title><author><name>Ashish Vaswani</name></author></entry></feed>""".encode()


class Parsing(unittest.TestCase):
    def test_accents(self):
        self.assertEqual(
            decode(r"""{\"o} {\'e} {\c{c}} \ss{} \& \% -- --- {{LoRA}}"""),
            "ö é ç ß & % – — LoRA",
        )
        self.assertEqual(decode(r"Fran\c{c}ois G{\"o}del"), "François Gödel")

    def test_scanner(self):
        text = r"""
        % @article{not-a-record,year=1999}
        @comment{nested { @article{fake} }}
        @string{abbr="CV" # "PR",}
        @string{full=abbr # { 2016}}
        @article( one , title="On {ResNet} and {A, B}", % inline comment
        author={de la Torre, Fernando and Others}, year=2016,booktitle=FULL,,,)
        """
        (row,) = parse(text)
        self.assertEqual(
            (row["journal"], row["author"], row["title"]),
            ("CVPR 2016", "de la Torre", "On ResNet and A, B"),
        )

    def test_bad_syntax(self):
        for s in [
            '@misc{x,title="a}',
            "@misc{x,title={a},title={b}}",
            "@misc{x,author={unclosed}",
        ]:
            with self.assertRaises(ValueError):
                parse(s)

    def test_names(self):
        for author, expected in [
            ("van der Maaten, Laurens", "van der Maaten"),
            ("Laurens van der Maaten", "van der Maaten"),
            ("Fernando de la Torre", "de la Torre"),
            ("LeCun, Yann", "LeCun"),
            ("Yann LeCun and X", "LeCun"),
            ("Xiao-Ming Li", "Li"),
            ("John Anderson", "Anderson"),
            ("{Science and Technology Group} and Smith, Jane", ""),
        ]:
            self.assertEqual(surname(author), expected)

    def test_apa_ieee(self):
        for line in [
            "LeCun, Y., Bengio, Y., & Hinton, G. (2015). Deep learning. Nature, 521, 436–444. https://doi.org/10.1038/nature14539",
            "[2] Y. LeCun, Y. Bengio, and G. Hinton, “Deep learning,” Nature, vol. 521, 2015, doi:10.1038/nature14539.",
        ]:
            self.assertEqual(
                check(parse(line)[0], Registry(fixture=load(FIX)))["status"], "review"
            )

    def test_preprint_styles(self):
        for line in [
            "Vaswani, A. (2017). Attention Is All You Need. arXiv:1706.03762v1",
            "[1] A. Vaswani et al. Attention Is All You Need. arXiv:1706.03762v1, 2017.",
            "Vaswani | 2017 | Attention Is All You Need | | https://arxiv.org/abs/1706.03762v1",
            "author\ttitle\tyear\tarxiv\nVaswani\tAttention Is All You Need\t2017\t1706.03762v1",
        ]:
            self.assertEqual(
                check(parse(line)[0], Registry(fixture=load(FIX)))["status"], "review"
            )

    def test_arxiv_origins(self):
        for field in [
            "eprint={1706.03762v1}",
            "note={arXiv:1706.03762v1}",
            "url={https://arxiv.org/pdf/1706.03762v1.pdf}",
        ]:
            self.assertEqual(parse("@misc{a," + field + "}")[0]["arxiv"], PRE)
        self.assertEqual(
            parse("@misc{a,archiveprefix={HAL},eprint={123}}")[0]["arxiv"], ""
        )

    def test_venue_names(self):
        for short, names in GROUPS.items():
            for name in names:
                self.assertEqual(venue(name), short)
        self.assertEqual(
            venue(
                "Proceedings of the 57th Annual Meeting of the Association for Computational Linguistics"
            ),
            "ACL",
        )
        self.assertEqual(
            venue("Advances in Neural Information Processing Systems 30 (NIPS 2017)"),
            "NeurIPS",
        )
        self.assertIsNone(venue("NeurIPS Workshops"))
        self.assertIsNone(venue("Nature Medicine"))
        self.assertIsNone(venue("CVPR Workshops"))
        self.assertNotEqual(venue("NAACL"), venue("ACL"))

    def test_benchmark_and_snapshot(self):
        with patch("http.client.HTTPSConnection", side_effect=AssertionError):
            report = make_report(ROWS, Registry(fixture=load(FIX), title_lookup=True))
        expected = load(EX / "expected.json")
        self.assertEqual(
            {r["input"]["label"]: r["status"] for r in report["results"]}, expected
        )
        self.assertEqual(len(report["checklist"]), 37)
        self.assertEqual(report["lookups"], 39)
        self.assertEqual(
            dict(report, mode="live"), load(ROOT / "benchmark/report.json")
        )
        run = load(ROOT / "benchmark/run.json")
        self.assertEqual(
            run["input_sha256"], hashlib.sha256(BIB.read_bytes()).hexdigest()
        )
        # One lookup may need several attempts. Verify each retry sequence
        # and the final response against the exact replay keys.
        attempts = {}
        for event in run["attempts"]:
            key = f"{event['source']}:{event['key']}"
            chain = attempts.setdefault(key, [])
            self.assertEqual(event["attempt"], len(chain) + 1)
            self.assertLessEqual(event["attempt"], 3)
            if chain:
                previous = chain[-1]
                self.assertTrue(
                    previous.get("network_error")
                    or previous.get("http") in (408, 429, 500, 502, 503, 504)
                )
            chain.append(event)
        snapshot = load(FIX)["responses"]
        self.assertEqual(set(attempts), set(snapshot))
        self.assertEqual(len(attempts), report["lookups"])
        for key, chain in attempts.items():
            self.assertEqual(chain[-1]["http"], snapshot[key]["http"])
        self.assertEqual(
            sum(
                x["status"] == "review"
                and x["matches"].get("journal", "").startswith("alias:")
                for x in report["results"]
            ),
            15,
        )
        self.assertEqual(
            markdown(dict(report, mode="live")),
            (ROOT / "benchmark/report.md").read_text(encoding="utf8"),
        )
        self.assertIn("Candidates", markdown(report))
        self.assertEqual(markdown(report).count("- [ ]"), 4 * 37)


class Routing(unittest.TestCase):
    def setUp(self):
        self.client = Registry(fixture=load(FIX), title_lookup=True)

    def test_doi_precedence(self):
        r = check(dict(BY_KEY["deep"], arxiv=PRE), self.client)
        self.assertEqual(r["source"], "crossref")
        self.assertEqual(len(self.client.cache), 1)

    def test_preprint_year(self):
        entry = atom(feed(), PRE)[0]
        self.assertEqual(entry["year"], "2017")
        self.assertEqual(entry["title"], "Attention Is All You Need")
        with self.assertRaises(ValueError):
            atom(feed("1706.03762v2"), PRE)

    def test_absent_id(self):
        c = Registry()
        self.addCleanup(c.close)
        body = b'<feed xmlns="http://www.w3.org/2005/Atom"><totalResults>0</totalResults></feed>'
        c.connections["arxiv"] = Mock()
        c.connections["arxiv"].getresponse.return_value = Mock(
            status=200, read=lambda n: body
        )
        self.assertEqual(check(BY_KEY["preAdam"], c)["status"], "invalid")

    def test_bad_identifier(self):
        for key in ["1706.03762v0", "1715.12345", "junk"]:
            self.assertEqual(
                check(dict(BY_KEY["preAdam"], arxiv=key), self.client)["status"],
                "invalid",
            )
        self.assertFalse(self.client.cache)

    def test_missing_fields(self):
        for key in ("title", "year", "author"):
            r = check(dict(BY_KEY["preAdam"], **{key: ""}), self.client)
            self.assertEqual(r["status"], "unverified")
            self.assertIn(key, r["missing"])

    def test_conflict_specific(self):
        self.assertEqual(
            set(check(BY_KEY["trapAuthor"], self.client)["conflicts"]), {"author"}
        )
        self.assertEqual(
            set(check(BY_KEY["trapYear"], self.client)["conflicts"]), {"year"}
        )
        self.assertEqual(len(check(BY_KEY["trapSwap"], self.client)["conflicts"]), 4)

    def test_corporate_author_not_guessed(self):
        row = parse(
            "@article{org, author={{Scientific Team}}, doi={10.1038/nature14539},title={Deep learning},year=2015,journal={Nature}}"
        )[0]
        self.assertEqual(check(row, self.client)["status"], "unverified")

    def test_disabled_search_never_connects(self):
        with patch("http.client.HTTPSConnection", side_effect=AssertionError):
            self.assertEqual(
                check(BY_KEY["attention"], Registry())["status"], "unverified"
            )
            self.assertEqual(
                check(parse("private prose")[0], Registry(title_lookup=True))["status"],
                "unverified",
            )

    def test_multiple_and_near(self):
        ambiguous = check(BY_KEY["trapTitle"], self.client)
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertGreater(ambiguous["total_candidates"], len(ambiguous["candidates"]))
        row = BY_KEY["attention"]
        work = check(row, self.client)["registered"]
        for change in [
            {"author": "Smith"},
            {"title": row["title"] + " II"},
            {"year": "2018"},
        ]:
            with patch.object(
                self.client,
                "lookup",
                return_value={
                    "http": 200,
                    "records": [dict(work, **change)],
                    "total": 1,
                },
            ):
                self.assertEqual(check(row, self.client)["status"], "ambiguous")

    def test_search_zero_or_missing(self):
        with patch.object(
            self.client, "lookup", return_value={"http": 200, "records": [], "total": 0}
        ):
            self.assertEqual(
                check(BY_KEY["batch"], self.client)["status"], "unverified"
            )
        self.assertEqual(
            check(dict(BY_KEY["batch"], year=""), self.client)["status"], "unverified"
        )

    def test_retry_and_privacy(self):
        with patch("time.sleep") as sleep:
            c = Registry("test@example.org", title_lookup=True)
            for source, row in [
                ("arxiv", BY_KEY["preAttention"]),
                ("openalex", BY_KEY["batch"]),
            ]:
                conn = Mock()
                c.connections[source] = conn
                body = (
                    feed()
                    if source == "arxiv"
                    else b'{"results":[],"meta":{"count":0}}'
                )
                conn.getresponse.side_effect = [
                    Mock(status=429, read=lambda n: b"", getheader=lambda _: "4"),
                    Mock(status=200, read=lambda n, value=body: value),
                ]
                for _ in range(2):
                    check(dict(row, note="PRIVATE", label="PRIVATE"), c)
                self.assertEqual(conn.request.call_count, 2)
                self.assertGreater(sleep.call_args.args[0], 3.7)
                call = conn.request.call_args
                self.assertNotIn("PRIVATE", str(call))
                self.assertNotIn("example.org", str(call))
                self.assertEqual(call.args[0], "GET")
                if source == "arxiv":
                    self.assertEqual(
                        parse_qs(urlsplit(call.args[1]).query), {"id_list": [PRE]}
                    )
                else:
                    self.assertNotIn("Ioffe", str(call))

    def test_malformed_response(self):
        c = Registry()
        c.connections["arxiv"] = Mock()
        c.connections["arxiv"].getresponse.return_value = Mock(
            status=200, read=lambda n: b"<html>failed</html>"
        )
        self.assertEqual(check(BY_KEY["preAdam"], c)["status"], "unverified")
        with self.assertRaises(ValueError):
            openalex({"results": [{"id": "untrusted"}], "meta": {"count": 1}})


class Integration(unittest.TestCase):
    def test_exit_and_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "source.bib"
            src.write_text(
                "@article{k, author={LeCun}, year=2015, title={Deep learning}, journal={Nature},doi={10.1038/nature14539}}"
            )
            original = src.read_bytes()
            args = ["--offline-fixture", str(FIX), str(src)]
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(args + ["--strict"]), 0)
                link = Path(d) / "alias"
                link.hardlink_to(src) if hasattr(link, "hardlink_to") else os.link(
                    src, link
                )
                for target in [src, link]:
                    with self.assertRaises(SystemExit) as exc:
                        main(args + ["-j", str(target)])
                    self.assertEqual(exc.exception.code, 2)
                self.assertEqual(original, src.read_bytes())

    def test_all_unresolved_exit_one(self):
        for key in ("trapSwap", "trapPdf", "trapTitle", "preAdam"):
            r = BY_KEY[key]
            line = " | ".join(
                [r[k] for k in ("author", "year", "title", "journal", "doi")]
            )
            with (
                patch("sys.stdin", io.StringIO(line)),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(
                    main(
                        [
                            "--offline-fixture",
                            str(FIX),
                            "--strict",
                            "--enable-title-lookup",
                        ]
                    ),
                    1,
                )

    def test_bad_fixture(self):
        with tempfile.TemporaryDirectory() as temp:
            f = Path(temp) / "f.json"
            f.write_text(
                '{"schema":2,"responses":{"crossref:10.1038/nature14539":{"http":200,"records":[{}],"total":1}}}'
            )
            with (
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as exc,
            ):
                main([str(BIB), "--offline-fixture", str(f)])
            self.assertEqual(exc.exception.code, 2)

    def test_skill_examples_and_report(self):
        skill = (ROOT / "skills/paper-preflight/SKILL.md").read_text(encoding="utf8")
        self.assertTrue(skill.startswith("---\nname: paper-preflight\ndescription: "))
        commands = (
            re.search(r"```sh\n(.*?)```", skill, re.DOTALL)[1].strip().splitlines()
        )
        for line in commands:
            args = shlex.split(line)[1:]
            self.assertNotIn("--online", args)
            self.assertIn("--summary-only", args)
            proc = subprocess.run(
                [sys.executable, "-m", "paper_preflight"] + args,
                cwd=ROOT,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertNotIn(b"trapSwap", proc.stdout)
            self.assertNotIn(b"10.1038", proc.stdout)
            self.assertIn(b"review 37", proc.stdout)


class BoundaryCases(unittest.TestCase):
    def test_conflicting_or_partial_consent(self):
        for options in [
            ["--enable-title-lookup", "--no-title-lookup"],
            ["--enable-title"],
        ]:
            with (
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as e,
            ):
                main(options + [str(BIB)])
            self.assertEqual(e.exception.code, 2)

    def test_no_accidental_merge(self):
        with self.assertRaises(ValueError):
            parse("@misc{x,title={First}}\n@misc{x,title={Second}}")

    def test_numeric_title(self):
        from paper_preflight.cite.check import normal

        for a, b in [("GPT-3.5", "GPT-35"), ("At -5 C", "At 5 C"), ("5%", "5")]:
            self.assertNotEqual(normal(a), normal(b))

    def test_identifier_variants(self):
        for line in [
            "10.48550/arXiv.1706.03762v1",
            "A | 2017 | Title | | 1706.03762v1",
            "@misc{x,url={https://arxiv.org/abs/1706.03762v1?query=private}}",
        ]:
            row = parse(line)[0]
            self.assertEqual((row["doi"], row["arxiv"]), ("", PRE))
        self.assertEqual(
            parse("https://doi.org/10.1038/nature14539?ref=private")[0]["doi"],
            "10.1038/nature14539",
        )
        self.assertEqual(
            check(parse("10.123/x")[0], Registry(fixture={}))["status"], "invalid"
        )


class AdversarialAudit(unittest.TestCase):
    """Regression cases for the independent review of the initial 2.0 release."""

    def setUp(self):
        self.client = Registry(fixture=load(FIX), title_lookup=True)

    def invoke(self, payload, *flags, source="-"):
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "paper_preflight.cite",
                "--offline-fixture",
                str(FIX),
                "--strict",
                *flags,
                "--",
                str(source),
            ],
            cwd=ROOT,
            input=payload,
            capture_output=True,
            check=False,
            env=dict(os.environ, PYTHONIOENCODING="utf-8:surrogateescape"),
        )

    @staticmethod
    def bib(key, label="item", **values):
        row = dict(BY_KEY[key], **values)
        attrs = ",\n".join(
            f"{name}={{{row[name]}}}"
            for name in ("author", "title", "year", "journal", "doi", "arxiv")
            if row[name]
        )
        return f"@article{{{label},\n{attrs}}}"

    def test_explicit_venue_strict(self):
        for key, bad, good, reason in [
            ("he", "CVPR 2015", "CVPR 2016", "venue year"),
            ("xl", "ACL 59th", "ACL 57th", "venue edition"),
        ]:
            with self.subTest(key=key):
                result = self.invoke(self.bib(key, journal=bad).encode())
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("mismatch", result.stdout.decode())
                self.assertIn(reason, result.stdout.decode())
                self.assertEqual(
                    self.invoke(self.bib(key, journal=good).encode()).returncode, 0
                )

    def test_apostrophe_year_strict_booktitle(self):
        # Exercise the exact BibTeX and CLI path, including the alias in parentheses.
        full = "IEEE Conference on Computer Vision and Pattern Recognition"
        for mark in ("'", "’"):
            for digits, status, code in [("15", "mismatch", 1), ("16", "review", 0)]:
                for title in (f"{full} (CVPR {mark}{digits})", f"CVPR{mark}{digits}"):
                    with self.subTest(title=title):
                        bib = self.bib("he", journal=title).replace(
                            "journal=", "booktitle="
                        )
                        result = self.invoke(bib.encode())
                        self.assertEqual(result.returncode, code, result.stderr)
                        self.assertIn(status, result.stdout.decode())
                        if code:
                            self.assertIn(
                                "venue year: '15 vs 2016", result.stdout.decode()
                            )

    def test_short_year_registry_and_event_are_independent(self):
        source = check(BY_KEY["he"], self.client)["registered"]
        for given, original, year, expected in [
            (
                "NeurIPS ’23",
                "Advances in Neural Information Processing Systems",
                "2023",
                "review",
            ),
            (
                "NeurIPS ’23",
                "Advances in Neural Information Processing Systems",
                "2024",
                "mismatch",
            ),
            (
                "(ICML '24)",
                "International Conference on Machine Learning 2024",
                "2024",
                "review",
            ),
            (
                "(ICML '24)",
                "International Conference on Machine Learning 2023",
                "2024",
                "mismatch",
            ),
            ("CVPR '15", "CVPR 2015", "2016", "mismatch"),
            ("CVPR 2015", "CVPR ’16", "2016", "mismatch"),
            ("CVPR '16", "CVPR ’15", "2016", "mismatch"),
            ("ICML '99", "ICML 1999", "1999", "review"),
            ("ICML 1999", "ICML 2099", "1999", "mismatch"),
        ]:
            row = dict(BY_KEY["he"], journal=given, year=year)
            data = dict(source, journal=original, year=year, years=[year])
            with (
                self.subTest(given=given, original=original, year=year),
                patch.object(
                    self.client, "lookup", return_value={"records": [data], "http": 200}
                ),
            ):
                r = check(row, self.client)
                self.assertEqual(r["status"], expected)
                if expected == "mismatch":
                    self.assertEqual(r["conflicts"], {"journal": [given, original]})
                    self.assertIn("venue year", r["note"])

    def test_short_year_is_not_an_arbitrary_number(self):
        from paper_preflight.cite.venues import event_conflicts

        for text in [
            "CVPR's 15 papers",
            "CVPR’s 15th session",
            "CVPR 15",
            "CVPR '15th",
            "CVPR '15.5",
            "CVPR '15%",
            "CVPR '15'",
            "NeurIPS 30",
            "Editor's choice ’15",
            "Journal ’15",
            "NotCVPR '15",
        ]:
            with self.subTest(text=text):
                self.assertEqual(event_conflicts(text, "CVPR 2016", "2016"), [])
        self.assertEqual(
            event_conflicts("ICML '24", "ICML ’23"), ["venue year: '23 vs '24"]
        )
        self.assertEqual(event_conflicts("ICML '24", "ICML"), [])

    def test_editions_and_dates_before_alias(self):
        row = dict(BY_KEY["he"], journal="ICML 39th 2022")
        data = dict(
            check(BY_KEY["he"], self.client)["registered"],
            journal="Proceedings of the 38th International Conference on Machine Learning 2021",
        )
        with patch.object(
            self.client, "lookup", return_value={"records": [data], "http": 200}
        ):
            r = check(row, self.client)
            self.assertEqual(
                r["conflicts"], {"journal": [row["journal"], data["journal"]]}
            )
            self.assertIn("venue year", r["note"])
            self.assertIn("venue edition", r["note"])
            self.assertNotIn("journal", r["matches"])
            self.assertEqual(
                check(dict(row, journal="ICML"), self.client)["status"], "review"
            )

    def test_mixed_input_reports_physical_line_number_before_lookup(self):
        good = "@article{a,doi={10.1038/nature14539}}"
        line = "LeCun (2016). Deep learning. Nature. doi:10.1038/nature14539"
        self.assertEqual(self.invoke(line.encode()).returncode, 1)
        for content, n in [
            (good + "\n" + line, 2),
            (line + "\n" + good, 1),
            (good + " " + line, 1),
            ("\ufeff\r\n% ok\r\n" + good + "\r\n\r\narXiv:1706.03762", 5),
            (good + "\nnoise\n@misc{b,year=2000}", 2),
        ]:
            with self.subTest(n=n, content=content):
                result = self.invoke(content.encode())
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn(f"BibTeX line {n}:", result.stderr.decode())
                self.assertIn("separate files", result.stderr.decode())
                self.assertNotIn("LeCun", result.stderr.decode())

    def test_legal_material_outside_entries(self):
        content = (
            '% comment\n@preamble{"hello"}\n@comment{another {entry}}\n@string{x="Nature"}\n'
            + self.bib("deep").replace("journal={Nature}", "journal=x")
            + "\n% last line"
        )
        self.assertEqual(self.invoke(content.encode()).returncode, 0)

    def test_tracking_suffix_all_inputs(self):
        doi = BY_KEY["deep"]["doi"]
        for token in [
            doi + "?utm_source=hidden",
            "doi:" + doi + "#hidden",
            "https://doi.org/" + doi + "?x=hidden#hash",
            doi + "%3fprivate=hidden",
            doi + "%2523hidden",
            doi + "&utm_medium=hidden",
            doi + "<hidden>",
            "@article{a,url={https://doi.org/" + doi + "#hidden}}",
            self.bib("deep", doi=doi + r"\#hidden"),
            "LeCun | 2015 | Deep learning | Nature | " + doi + "?hidden",
            "doi\tyear\n" + doi + "#hidden\t2015",
        ]:
            with self.subTest(token=token):
                row = parse(token)[0]
                r = check(row, self.client)
                self.assertEqual(r["status"], "invalid")
                self.assertEqual(r["candidate"], doi)
                self.assertNotIn("hidden", json.dumps(r))
                self.assertIn("suffix", r["note"])
        self.assertEqual(list(self.client.cache), ["crossref:" + doi])

    def test_request_path_and_failed_candidate(self):
        from paper_preflight.cite.sources import endpoint

        doi = BY_KEY["deep"]["doi"]
        c = Registry()
        conn = c.connection = Mock()
        conn.getresponse.return_value = Mock(status=404, read=lambda _: b"")
        for tail in ["?utm_source=hidden", "#hidden", "%3Fhidden"]:
            r = check(parse(doi + tail)[0], c)
            self.assertEqual(r["status"], "invalid")
            self.assertNotIn("candidate", r)
            with self.assertRaises(ValueError):
                endpoint("crossref", doi + tail, "")
        self.assertEqual(conn.request.call_count, 1)
        self.assertEqual(conn.request.call_args.args, ("GET", "/works/" + doi))
        self.assertNotIn("hidden", str(c.attempts))
        self.assertNotIn(
            "candidate", check(parse(doi + "?hidden")[0], Registry(fixture={}))
        )

    def test_summary_only_no_sensitive_fields(self):
        data = "\n".join(
            [
                self.bib(
                    "deep", "secretkey", author="PrivateSurname", title="DraftTitle"
                ),
                self.bib("deep", "secret2"),
                self.bib("trapPdf", "secret3"),
                self.bib("trapTitle", "secret4"),
                "@misc{secret5,title={Withheld}}",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            js, md = Path(tmp) / "audit.json", Path(tmp) / "audit.md"
            p = self.invoke(
                data.encode(),
                "--summary-only",
                "--enable-title-lookup",
                "-j",
                str(js),
                "-m",
                str(md),
            )
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertEqual(p.stderr, b"")
            self.assertEqual(
                p.stdout.decode().strip(),
                "invalid 1  mismatch 1  ambiguous 1  review 1  unverified 1",
            )
            for private in ["secretkey", "PrivateSurname", "DraftTitle", "Withheld"]:
                for out in [js, md]:
                    self.assertNotIn(private, out.read_text(encoding="utf8"))

    def test_live_summary_has_no_timing_or_identifiers(self):
        with (
            patch("sys.stdin", io.StringIO(self.bib("deep", "secretkey"))),
            patch.object(
                Registry, "request", return_value={"error": "private diagnostic"}
            ),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            self.assertEqual(main(["--summary-only", "--online", "-"]), 0)
        self.assertEqual(
            stdout.getvalue().splitlines(),
            [
                "invalid 0  mismatch 0  ambiguous 0  review 0  unverified 1",
            ],
        )

    def test_journal_abbreviations_and_boundaries(self):
        for short, long in [
            ("Mach. Learn.", "Machine Learning"),
            ("Nat. Mach. Intell.", "Nature Machine Intelligence"),
            ("Nat. Commun.", "Nature Communications"),
            ("Nat. Methods", "Nature Methods"),
            ("IEEE Trans. Pattern Anal. Mach. Intell.", "TPAMI"),
            ("J. Mach. Learn. Res.", "JMLR"),
            ("Commun. ACM", "Communications of the ACM"),
            ("Artif. Intell.", "Artificial Intelligence"),
        ]:
            self.assertIsNotNone(venue(short))
            self.assertEqual(venue(short), venue(long))
        for journal in [
            "Nature Medicine",
            "Nature Methods",
            "Nat. Commun.",
            "Nature Genetics",
        ]:
            self.assertEqual(
                check(dict(BY_KEY["deep"], journal=journal), self.client)["status"],
                "mismatch",
            )
        self.assertEqual(
            self.invoke(self.bib("svm", journal="Mach. Learn.").encode()).returncode, 0
        )

    def test_binary_stdin_and_file_same_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "broken.bib"
            for payload in [b"\xff\xfe", b"\x80abc", b"\x00\x00", b"\xed\xa0\x80"]:
                path.write_bytes(payload)
                one = self.invoke(payload)
                two = self.invoke(b"", source=path)
                for result in [one, two]:
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, b"")
                    self.assertIn("Invalid UTF-8 text", result.stderr.decode())
                    self.assertIn("输入须为有效", result.stderr.decode())
                self.assertEqual(one.stderr, two.stderr)

    def test_fifteen_dirty_bibtex_rows(self):
        cases = [
            ("he", {"journal": "CVPR 2015"}, "mismatch"),
            ("xl", {"journal": "ACL 59th"}, "mismatch"),
            ("xl", {"journal": "ACL 57th"}, "review"),
            ("he", {"journal": "CVPR 2016"}, "review"),
            ("svm", {"journal": "Mach. Learn."}, "review"),
            ("deep", {"journal": "Nature Medicine"}, "mismatch"),
            ("deep", {"doi": "10.1038/nature14539?utm_source=demo"}, "invalid"),
            ("deep", {"doi": "https://doi.org/10.1038/nature14539#demo"}, "invalid"),
            ("trapPdf", {}, "invalid"),
            ("trapSwap", {}, "mismatch"),
            ("preAttention", {}, "review"),
            ("preLora", {"author": ""}, "unverified"),
            ("trapTitle", {}, "ambiguous"),
            ("tsne", {}, "review"),
            ("deep", {"year": "2016"}, "mismatch"),
        ]
        data = "\n".join(
            self.bib(key, f"row{i}", **values)
            for i, (key, values, _) in enumerate(cases)
        )
        report = make_report(parse(data), self.client)
        self.assertEqual(
            [x["status"] for x in report["results"]], [x[2] for x in cases]
        )
        self.assertEqual(
            report["counts"],
            {"mismatch": 5, "invalid": 3, "review": 5, "unverified": 1, "ambiguous": 1},
        )
