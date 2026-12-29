"""End-to-end contracts run without a registry or a TeX installation."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from paper_preflight.cli import main

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmark"


def cli(*args, code=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            actual = main(list(map(str, args)))
        except SystemExit as exc:
            actual = exc.code
    if actual != code:
        raise AssertionError((actual, out.getvalue(), err.getvalue()))
    return out.getvalue() + err.getvalue()


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)

    def file(self, name, content):
        path = self.root / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def findings(self, command, path, *args, code=0):
        return json.loads(
            cli(command, path, *args, "--strict", "--format", "json", code=code)
        )["findings"]


class Blind(Case):
    def blind(self, content, *args, code=0, ext="tex"):
        path = self.file("paper." + ext, content)
        return [i["rule"] for i in self.findings("blind", path, *args, code=code)]

    def test_comments(self):
        self.assertEqual(
            self.blind(
                "% \\author{Private}\n\\author{Anonymous Authors}\n90\\% % TODO:\n\\\\% FIXME:\nanon@example.invalid"
            ),
            ["BLIND.CLEAR"],
        )
        self.assertIn("BLIND.DRAFT", self.blind(r"20\% TODO: yes", code=1))

    def test_author_macro(self):
        self.assertEqual(self.blind(r"\author{\custom{Author}}"), ["BLIND.MACRO"])

    def test_draft(self):
        for token in [
            r"\author{Writer}",
            r"\thanks{Thanks}",
            r"\section*{Acknowledgments}",
            r"\begin{acks}",
            "NSFC",
            "Grant No. 01",
            "Supported by X",
            "[?]",
            "??",
            "XXX:",
            "FIXME:",
        ]:
            with self.subTest(token=token):
                self.blind(token, code=1)

    def test_home_paths(self):
        for path in [
            "/" + "Users" + "/tester/file",
            "/home/tester/file",
            r"C:\Users\tester\file",
        ]:
            self.assertIn("BLIND.PATH", self.blind(path, code=1, ext="md"))

    def test_public_links(self):
        link = "https://github.com/pytorch/pytorch"
        self.assertEqual(self.blind(link), ["BLIND.REPO"])
        allowed = self.file("allowed", link + "\n")
        self.assertEqual(self.blind(link, "--allowlist", allowed), ["BLIND.CLEAR"])
        self.assertEqual(
            self.blind(link + "-extra", "--allowlist", allowed), ["BLIND.REPO"]
        )
        self.assertEqual(
            self.blind(
                link, "--allowlist", allowed, "--deny-handle", "PyTorch", code=1
            ),
            ["BLIND.HANDLE"],
        )
        self.assertIn("BLIND.NAME", self.blind(link, "--deny-name", "pytorch", code=1))
        self.assertNotIn("BLIND.HANDLE", self.blind(link, "--deny-handle", "torch"))

    def test_metadata(self):
        data = b"%PDF-1.4\n2 0 obj << /Author (Alice Smith) /Creator (Bob Example) >> endobj\ntrailer <</Info 2 0 R>>"
        self.assertEqual(
            self.blind(data, ext="pdf", code=1),
            ["BLIND.PDF_AUTHOR", "BLIND.PDF_CREATOR"],
        )
        self.assertEqual(
            self.blind(
                data.replace(b"Alice Smith", b"Anonymous").replace(
                    b"Bob Example", b"Adobe Acrobat"
                ),
                ext="pdf",
            ),
            ["BLIND.CLEAR"],
        )

    def test_xmp(self):
        xmp = b"%PDF-1.7\n<dc:creator><rdf:Seq><rdf:li>Sam Example</rdf:li></rdf:Seq></dc:creator><pdf:Producer>/home/tester/name</pdf:Producer><xmp:CreatorTool>Jo Example</xmp:CreatorTool>"
        self.assertEqual(
            self.blind(xmp, ext="pdf", code=1),
            ["BLIND.PDF_AUTHOR", "BLIND.PATH", "BLIND.PDF_CREATOR"],
        )

    def test_metadata_utf16(self):
        encoded = "Writer".encode("utf-16").hex()
        self.assertIn(
            "BLIND.PDF_AUTHOR",
            self.blind(
                "%PDF-1.4\n/Info << /Author <" + encoded + "> >>", ext="pdf", code=1
            ),
        )

    def test_software_names(self):
        for tool in (
            "Google Docs",
            "Microsoft Word",
            "LaTeX with hyperref",
            "Adobe Illustrator",
        ):
            self.assertEqual(
                self.blind("%PDF-1.7\n/Creator (" + tool + ")", ext="pdf"),
                ["BLIND.CLEAR"],
            )

    def test_encrypted(self):
        self.assertEqual(
            self.blind("%PDF-1.7\n/Encrypt /Author (Somebody)", ext="pdf"),
            ["BLIND.PDF_ENCRYPTED"],
        )


class Tables(Case):
    def table(self, rows, *args, code=0, spec="lrr"):
        path = self.file(
            "table.tex",
            r"\begin{tabular}{" + spec + "}\n" + rows + "\n" + r"\end{tabular}",
        )
        return [
            (x["status"], x["rule"])
            for x in self.findings("tables", path, *args, code=code)
        ]

    def test_rank(self):
        rows = r"""Method & Acc $\uparrow$ & Loss $\downarrow$ \\ \midrule
        A & $\textbf{95.5} \pm 0.3$ & \underline{1.2} \\
        B & \underline{93.2} & \textbf{0.8} \\ \bottomrule"""
        self.table(rows)
        bad = self.table(rows.replace("95.5", "90.5"), code=1)
        self.assertIn(("FAIL", "TABLE.BOLD"), bad)
        self.assertIn(("FAIL", "TABLE.UNDERLINE"), bad)

    def test_groups(self):
        rows = r"""M & F1 & MAE \\ \midrule
        A & \textbf{1} & 3 \\ B & 0 & 2 \\
        \midrule C & \textbf{4} & 1 \\ D & 3 & 6 \\"""
        self.assertEqual(self.table(rows).count(("PASS", "TABLE.COLUMNS")), 2)

    def test_unknown_and_overrides(self):
        rows = r"M & Score & Error \\ A & \textbf{1} & 3 \\ B & 2 & 2 \\"
        self.assertIn(("SKIP", "TABLE.DIRECTION"), self.table(rows))
        self.table(rows, "--lower-is-better", "2")
        self.table(rows, "--higher-is-better", "Score", code=1)

    def test_average_and_precision(self):
        rows = (
            r"M & F1 & PPL \\ A & 1.0 & 1.00 \\ B & 1.1 & 2.0 \\ Mean & 1.0 & 1.50 \\"
        )
        result = self.table(rows)
        self.assertEqual(result.count(("PASS", "TABLE.AVG")), 2)
        self.assertIn(("WARN", "TABLE.PRECISION"), result)
        self.assertIn(
            ("FAIL", "TABLE.AVG"), self.table(rows.replace("1.50", "1.51"), code=1)
        )

    def test_percent_mean(self):
        rows = r"M & F1 & Acc & Average \\ A & 75\% & 85\% & 80\% \\ % B & 1 \\"
        self.assertIn(("PASS", "TABLE.AVG"), self.table(rows, spec="lrrr"))
        self.assertIn(
            ("FAIL", "TABLE.AVG"),
            self.table(rows.replace("80", "81"), spec="lrrr", code=1),
        )

    def test_conflicting_signals_and_mixed_units(self):
        rows = r"M & Acc ↓ & Loss \\ A & \textbf{1} & 2\% \\ B & 3 & 4 \\"
        result = self.table(rows)
        self.assertIn(("SKIP", "TABLE.MIXED"), result)
        self.assertIn(("SKIP", "TABLE.DIRECTION"), result)

    def test_bad_width(self):
        self.assertIn(
            ("FAIL", "TABLE.COLUMNS"),
            self.table(r"M & F1 & Loss \\ A & 0.9 \\", code=1),
        )

    def test_merged_and_macros(self):
        for macro in (r"\multirow{2}{*}{Z}", r"\multicolumn{2}{c}{X}", r"\custom{1}"):
            result = self.table(
                r"M & F1 & BLEU \\ \midrule A & " + macro + r" \\ \midrule B & 1 & 2 \\"
            )
            self.assertIn(("SKIP", "TABLE.MACRO"), result)
            self.assertIn(("PASS", "TABLE.COLUMNS"), result)

    def test_tie(self):
        rows = r"M & F1 & Acc \\ A & \underline{1} & 2 \\ B & 1 & 2 \\"
        self.assertIn(("SKIP", "TABLE.TIE"), self.table(rows))

    def test_public_numbers(self):
        rows = self.findings("tables", BENCH / "dora-flat.tex", code=1)
        self.assertEqual(sum(x["rule"] == "TABLE.AVG" for x in rows), 19)
        self.assertEqual([x["line"] for x in rows if x["status"] == "FAIL"], [13])
        self.assertEqual(
            self.findings("tables", BENCH / "dora-raw.tex")[0]["status"], "SKIP"
        )


class Figures(Case):
    def test_density_does_not_override_dpi(self):
        item = self.findings("figs", BENCH / "plot.png")[0]
        self.assertAlmostEqual(item["dpi"], 1200 / 3.3, places=3)
        self.assertAlmostEqual(item["density_tag"][0], 72, places=1)
        self.findings("figs", BENCH / "plot.png", "--column-width-in", "6.8", code=1)
        jpeg = self.findings("figs", BENCH / "preview.jpg", code=1)[0]
        self.assertEqual(jpeg["density_tag"], [600, 600])
        self.assertAlmostEqual(jpeg["dpi"], 600 / 3.3, places=3)

    def test_sof0(self):
        header = b"\xff\xd8\xff\xc0\x00\x0b\x08\x01\x2c\x03\xde\x01\x01\x11\x00\xff\xd9"
        self.assertEqual(
            self.findings("figs", self.file("a.jpg", header))[0]["dpi"], 300
        )

    def test_svg(self):
        for href, level in [
            ("data:image/png;base64,AA==", "WARN"),
            ("pic.jpeg", "WARN"),
            ("other.svg", "SKIP"),
        ]:
            path = self.file("art.svg", f'<svg><image href="{href}"/></svg>')
            self.assertEqual(self.findings("figs", path)[0]["status"], level)
        self.findings("figs", self.file("art.svg", "<svg><path/></svg>"))

    def test_pdf(self):
        self.assertEqual(
            self.findings("figs", BENCH / "page.pdf")[-1]["page_dpi"], [240, 240]
        )
        for key, status in [
            ("", "WARN"),
            ("/FontFile 3 0 R", "PASS"),
            ("/FontFile2 3 0 R", "PASS"),
            ("/FontFile3 3 0 R", "PASS"),
        ]:
            path = self.file(
                "a.pdf",
                "%PDF-1.4\n1 0 obj << /Type /FontDescriptor " + key + " >> endobj",
            )
            self.assertEqual(self.findings("figs", path)[0]["status"], status)

    def test_inline_descriptor(self):
        path = self.file(
            "a.pdf",
            "%PDF-1.4\n1 0 obj << /FontDescriptor << /FontName /Demo >> >> endobj",
        )
        self.assertEqual(self.findings("figs", path)[0]["status"], "WARN")

    def test_no_scale_guesses(self):
        path = self.file(
            "a.pdf",
            "%PDF-1.4\n1 0 obj << /Subtype /Image /Width 20 /Height 10 >> endobj",
        )
        self.assertEqual(self.findings("figs", path)[-1]["rule"], "FIG.PDF_SCALE")

    def test_bad_inputs(self):
        for name in ("a.png", "a.jpg", "a.pdf", "a.svg"):
            cli("figs", self.file(name, b"wrong"), code=2)
        for width in ("0", "-1", "nan", "inf"):
            cli("figs", BENCH / "plot.png", "--column-width-in", width, code=2)


class Dispatcher(Case):
    def test_strict(self):
        cli("check", BENCH / "leaks.tex")
        cli("check", BENCH / "leaks.tex", "--strict", code=1)
        cli("check", BENCH / "plot.png", "--strict")
        cli("check", self.root, code=2)

    def test_empty_or_binary(self):
        for payload in (b"", b" \n", b"\xff", b"\0"):
            for command, ext in [
                ("check", "tex"),
                ("blind", "md"),
                ("tables", "tex"),
                ("cite", "bib"),
                ("figs", "png"),
            ]:
                cli(command, self.file("a." + ext, payload), code=2)

    def test_overwrite(self):
        src = self.file("a.tex", "Clean")
        path = self.file("b.md", "old")
        cli("blind", src, "--out", path, code=2)
        self.assertEqual(path.read_text(), "old")
        cli("blind", src, "--out", path, "--format", "md", "--force")
        self.assertIn("BLIND.CLEAR", path.read_text())
        cli("blind", src, "--out", src, "--force", code=2)
        link = self.root / "alias"
        link.symlink_to(src)
        cli("check", src, "--out", link, "--force", code=2)
        self.assertEqual(src.read_text(), "Clean")

    def test_force_never_replaces_project_source(self):
        src = self.file("main.tex", "Clean")
        cli("check", self.root, "--out", src, "--force", code=2)
        self.assertEqual(src.read_text(), "Clean")

    def test_offline(self):
        with patch("http.client.HTTPSConnection", side_effect=AssertionError):
            cli("cite", BENCH / "dora.bib", "--strict", code=1)
            cli("check", BENCH, "--enable-title-lookup")
            cli("check", BENCH, "--offline-fixture", BENCH / "dora.json")
            cli(
                "cite",
                BENCH / "dora.bib",
                "--offline-fixture",
                BENCH / "dora.json",
                "--strict",
            )

    def test_summary_only(self):
        reports = tempfile.TemporaryDirectory()
        self.addCleanup(reports.cleanup)
        bib = self.file(
            "Secret.bib",
            "@misc{SecretKey, title={SecretText},author={SecretAuthor},year={2020}}",
        )
        self.file("Secret.tex", r"\author{SecretAuthor}")
        for cmd, target in [
            ("check", self.root),
            ("cite", bib),
            ("blind", self.root),
            ("tables", self.root),
        ]:
            for fmt in ("md", "json"):
                out = Path(reports.name) / f"{cmd}-{fmt}.json"
                result = cli(
                    cmd,
                    target,
                    "--summary-only",
                    "--out",
                    out,
                    "--force",
                    "--format",
                    fmt,
                )
                self.assertNotIn("Secret", result + out.read_text())
        for cmd in ("cite", "blind", "check", "figs", "tables"):
            result = cli(cmd, "SecretMissing", "--summary-only", code=2)
            self.assertNotIn("Secret", result)
            result = cli(
                cmd,
                "SecretMissing",
                "--summary-only",
                "--format",
                "SecretFormat",
                code=2,
            )
            self.assertNotIn("Secret", result)

    def test_all_modules(self):
        items = self.findings(
            "check", BENCH, "--offline-fixture", BENCH / "dora.json", code=1
        )
        self.assertEqual(
            {x["rule"].split(".")[0] for x in items}, {"CITE", "TABLE", "FIG", "BLIND"}
        )

    def test_no_implicit_hidden_files(self):
        self.file("README.md", "clean")
        self.file(".hidden.tex", "TODO:")
        self.file("ignored.py", "TODO:")
        cli("check", self.root, "--strict")
        self.file("setup.py", "TODO:")
        cli("check", self.root, "--strict", code=1)
