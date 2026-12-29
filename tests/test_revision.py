"""Offline acceptance checks. Set PP_TEST_CLI to exercise an installed executable."""

import ast
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

import paper_preflight
from paper_preflight.cli import main

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "benchmark"
ANON = b"%PDF-1.7\n1 0 obj << /Author (Anonymous) >> endobj\n"
XML = b"<dc:creator><rdf:Seq><rdf:li>Sample Writer</rdf:li></rdf:Seq></dc:creator>"


def xmp(payload, filters=b"/Filter /FlateDecode", kind=b"/Type /Metadata"):
    return (
        ANON
        + b"2 0 obj <<"
        + kind
        + b" "
        + filters
        + b" /Length "
        + str(len(payload)).encode()
        + b">>\nstream\r\n"
        + payload
        + b"\nendstream\nendobj\ntrailer << /Info 1 0 R >>\n%%EOF"
    )


def object_stream(
    entries,
    *,
    container=50,
    filters=b"/Filter /FlateDecode",
    index=None,
    first=None,
    count=None,
    payload=None,
):
    body = bytearray()
    pairs = []
    for number, obj in entries:
        pairs.append(b"%d %d " % (number, len(body)))
        body.extend(obj + b"\n")
    if index is None:
        index = b"".join(pairs)
    if first is None:
        first = len(index)
    if count is None:
        count = len(entries)
    if payload is None:
        payload = zlib.compress(index + body)
    header = b"%d 0 obj << /Type /ObjStm /N %d /First %d %s /Length %d >>\nstream\n" % (
        container,
        count,
        first,
        filters,
        len(payload),
    )
    return header + payload + b"\nendstream\nendobj\n"


class Revision(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)

    def write(self, name, data):
        path = self.base / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def output(self, expected, *argv):
        args = [str(x) for x in argv]
        exe = os.environ.get("PP_TEST_CLI")
        if exe:
            proc = subprocess.run(
                [exe, *args],
                capture_output=True,
                text=True,
                cwd=self.base,
                encoding="utf8",
            )
            code, out, err = proc.returncode, proc.stdout, proc.stderr
        else:
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    code = main(args)
                except SystemExit as e:
                    code = e.code
            out, err = stdout.getvalue(), stderr.getvalue()
        self.assertEqual(code, expected, (args, out, err))
        if expected == 2:
            self.assertFalse(out)
            self.assertNotIn("Traceback", err)
            if "--summary-only" in args:
                self.assertEqual(err, "ERROR INPUT_OR_ARGUMENTS\n")
            elif "-q" in args or "--quiet" in args:
                self.assertIn("Report exists", err)
                self.assertIn("--force", err)
            return ""
        self.assertFalse(err)
        return out

    def command(self, expected, *argv):
        return json.loads(self.output(expected, *argv) or "{}")

    def inspect(self, cmd, path, code=0, *args):
        return self.command(code, cmd, path, "--strict", "--format", "json", *args)

    def test_input_identity_for_every_command(self):
        for cmd, fixture in [
            ("blind", "leaks.tex"),
            ("check", "dora-flat.tex"),
            ("cite", "dora.bib"),
            ("tables", "dora-flat.tex"),
            ("figs", "plot.png"),
        ]:
            with self.subTest(command=cmd):
                original = (PUBLIC / fixture).read_bytes()
                src = self.write(cmd + Path(fixture).suffix, original)
                alias = src.with_name(src.name.upper())
                if not alias.exists():
                    # Same inode on case-sensitive CI. Native volumes exercise the
                    # case-only alias with a link count of one.
                    os.link(src, alias)
                else:
                    self.assertEqual(src.stat().st_nlink, 1)
                self.assertTrue(alias.samefile(src))
                self.inspect(cmd, src, 2, "--out", alias, "--force")
                self.assertEqual(src.read_bytes(), original)
                self.assertTrue(alias.samefile(src))

    def test_directory_also_protects_unhandled_files(self):
        project = self.base / "paper"
        project.mkdir()
        self.write("paper/main.tex", "Clean")
        dest = self.write("paper/notes.bin", b"preserve")
        alias = self.base / "linked"
        alias.symlink_to(project, target_is_directory=True)
        self.inspect("check", project, 2, "--force", "--out", alias / dest.name)
        self.assertEqual(dest.read_bytes(), b"preserve")
        other = self.write("outside.json", "old")
        self.inspect("check", project, 0, "--force", "--out", other)
        self.assertEqual(json.loads(other.read_text())["counts"]["FAIL"], 0)

    def test_auxiliary_inputs_and_output_aliases(self):
        fixture = self.write("snapshot.json", (PUBLIC / "dora.json").read_bytes())
        original = fixture.read_bytes()
        for cmd in ("check", "cite"):
            self.inspect(
                cmd,
                PUBLIC / "dora.bib",
                2,
                "--offline-fixture",
                fixture,
                "--out",
                fixture,
                "--force",
            )
        self.assertEqual(fixture.read_bytes(), original)
        self.inspect(
            "cite",
            PUBLIC / "dora.bib",
            2,
            "-j",
            self.base / "one",
            "-m",
            self.base / "ONE",
            "--force",
        )
        self.assertFalse((self.base / "one").exists())

    def test_repository_owner_overrides_exact_allowlist(self):
        cases = [
            f"https://MyLab.{host}.io{tail}"
            for host in ("github", "gitlab")
            for tail in ("", "/", ":443", "/project", "?ref=site", "#top")
        ]
        cases += [
            f"https://{host}/mylab{tail}"
            for host in ("github.com", "gitlab.com", "bitbucket.org")
            for tail in (
                "?tab=repositories",
                "#frag",
                ".git",
                "/",
                "/code.git",
                "/code?view=1",
            )
        ]
        cases += [
            "github.com:443/MYLAB",
            "HTTP://www.GitHub.com/mylab.git?ref=x",
            "mylab.gitlab.io",
            "https://github.com/my%6Cab",
        ]
        for url in cases:
            with self.subTest(url=url):
                src = self.write("README.md", "(" + url + ").")
                allowed = self.write("allowed", url)
                result = self.inspect(
                    "blind", src, 1, "--deny-handle", "@MyLab", "--allowlist", allowed
                )
                self.assertEqual(result["rules"], {"BLIND.HANDLE": 1})

    def test_public_link_boundaries(self):
        for url in (
            "https://other.github.io",
            "https://github.com/mylab-tools",
            "gitlab.com/team/mylab",
        ):
            src = self.write("README.md", url)
            self.assertEqual(
                self.inspect("blind", src, 0, "--deny-handle", "mylab")["rules"],
                {"BLIND.REPO": 1},
            )
            self.assertEqual(
                self.inspect(
                    "blind", src, 0, "--allowlist", self.write("allowed", url)
                )["rules"],
                {"BLIND.CLEAR": 1},
            )

    def test_pdf_title_is_not_a_stream(self):
        for title in (b"A stream of data", b"A >>stream\nword", rb"stream \(data\)"):
            src = self.write(
                "main.pdf",
                b"%PDF-1.4\n1 0 obj << /Creator (pdfTeX) /Title ("
                + title
                + b") /Author (Sample Writer) >> endobj\ntrailer << /Info 1 0 R >>",
            )
            self.assertEqual(
                self.inspect("blind", src, 1)["rules"], {"BLIND.PDF_AUTHOR": 1}
            )

    def test_flate_and_plain_metadata(self):
        for marker in (b"/Type /Metadata", b"/Subtype /XML"):
            for filt in (b"/Filter /FlateDecode", b"/Filter [/FlateDecode]", b""):
                src = self.write(
                    "main.pdf", xmp(zlib.compress(XML) if filt else XML, filt, marker)
                )
                self.assertEqual(
                    self.inspect("blind", src, 1)["rules"], {"BLIND.PDF_AUTHOR": 1}
                )
                self.assertIn(
                    "BLIND.PDF_AUTHOR", self.inspect("check", src, 1)["rules"]
                )

    def test_unreadable_xmp_reports_skip(self):
        for data, rule in [
            (xmp(b"bad"), "BLIND.XMP_DECODE"),
            (xmp(zlib.compress(XML)[:-4]), "BLIND.XMP_DECODE"),
            (xmp(XML, b"/Filter /ASCII85Decode"), "BLIND.XMP_FILTER"),
            (xmp(XML, b"/Filter [/FlateDecode /Crypt]"), "BLIND.XMP_FILTER"),
            (xmp(zlib.compress(b"x" * (4 * 1024 * 1024 + 1))), "BLIND.XMP_LIMIT"),
            (xmp(zlib.compress(XML)) + b"\n/Encrypt 99 0 R", "BLIND.PDF_ENCRYPTED"),
        ]:
            with self.subTest(rule=rule):
                report = self.inspect("blind", self.write("main.pdf", data))
                self.assertEqual(report["rules"], {rule: 1})
                self.assertEqual(report["counts"]["SKIP"], 1)

    def test_percent_is_file_specific(self):
        for name in ("README.md", "notes.txt", "setup.py", "pyproject.toml"):
            src = self.write(name, "% complete writer@example.invalid")
            self.assertIn("BLIND.EMAIL", self.inspect("blind", src, 1)["rules"])
        for suffix in (".tex", ".bib", ".cls", ".sty"):
            src = self.write("a" + suffix, "% complete writer@example.invalid")
            self.assertIn("BLIND.CLEAR", self.inspect("blind", src)["rules"])

    def test_literal_code_and_prose(self):
        for code in (
            r"\verb|??|",
            r"\verb*[??[",
            r"\lstinline![?]!",
            r"\lstinline[language=C]|??|",
            r"\verb+90% [?]+",
        ):
            self.inspect("blind", self.write("main.tex", code))
            self.inspect("blind", self.write("main.tex", code + " see ??"), 1)
        self.inspect(
            "blind", self.write("main.tex", r"\verb|writer@example.invalid|"), 1
        )

    def test_separate_mean_row(self):
        prefix = r"\begin{tabular}{lr}\toprule Model & Acc \\ \midrule A & 85.2 \\ B & 87.2 \\ \midrule "
        for label in ("Mean", "Avg", "Average"):
            for value, status in (("86.7", 1), ("86.2", 0)):
                src = self.write(
                    "main.tex",
                    prefix + label + " & " + value + r" \\ \bottomrule\end{tabular}",
                )
                result = self.inspect("tables", src, status)
                mean = [r for r in result["findings"] if r["rule"] == "TABLE.AVG"]
                self.assertEqual(len(mean), 1)
                self.assertIn("86.2", mean[0]["message"])
                self.assertEqual(mean[0]["status"], "FAIL" if status else "PASS")

    def test_separate_mean_ambiguous(self):
        source = r"\begin{tabular}{lr} X & F1 \\ \midrule A & 4 \\ B & 8 \\ \midrule C & 7 \\ D & 9 \\ \midrule Avg & 2 \\ \end{tabular}"
        rules = self.inspect("tables", self.write("main.tex", source))["rules"]
        self.assertIn("TABLE.AVG_SCOPE", rules)
        self.assertNotIn("TABLE.AVG", rules)

    def test_wrapped_owners(self):
        urls = [
            "https://mylab.github.io",
            "https://mylab.gitlab.io",
            "https://github.com/mylab",
            "https://gitlab.com/mylab",
            "https://bitbucket.org/mylab",
            "https://github.com/mylab?tab=repositories",
        ]
        allowed = self.write("public.txt", "\n".join(urls))
        for ext, wrappers in [
            (
                "md",
                [
                    ("\x60", "\x60"),
                    ("|", "|"),
                    ("'", "'"),
                    ('"', '"'),
                    ("<", ">"),
                    ("{", "}"),
                    ("[", "]"),
                    ("(", ")"),
                    ("[link](", ")"),
                ],
            ),
            (
                "tex",
                [
                    (r"\verb|", "|"),
                    (r"\verb+", "+"),
                    (r"\url{", "}"),
                    (r"\href{", "}{code}"),
                    (r"\lstinline!", "!"),
                ],
            ),
        ]:
            lines = [a + url + b + "." for a, b in wrappers for url in urls]
            src = self.write("paper." + ext, "\n".join(lines))
            for command in ("blind", "check"):
                with self.subTest(command=command, ext=ext):
                    report = self.inspect(
                        command,
                        src,
                        1,
                        "--deny-handle",
                        "mylab",
                        "--allowlist",
                        allowed,
                    )
                    self.assertEqual(
                        [
                            r["line"]
                            for r in report["findings"]
                            if r["rule"] == "BLIND.HANDLE"
                        ],
                        list(range(1, len(lines) + 1)),
                    )
                    self.assertNotIn("BLIND.REPO", report["rules"])
                    self.assertIn(
                        "BLIND.CLEAR",
                        self.inspect(command, src, 0, "--allowlist", allowed)["rules"],
                    )

    def test_literal_object_boundaries(self):
        for title in (
            b"A endobj of data",
            b"nested (endobj >> (stream)) text",
            rb"escape \) endobj \( \\",
            b">> stream\nendobj",
            b"endobj 9 0 obj << /Author (Anonymous) >>",
        ):
            header = (
                b"<< /Creator (pdfTeX) /Title ("
                + title
                + b") /Subject <656e646f626a> /Author (Sample Writer) >>"
            )
            for template in [
                b"1 0 obj %s endobj\ntrailer << /Info 1 0 R >>",
                b"trailer << /Info %s >>",
                b"6 0 obj << /Type /Catalog >> endobj\ntrailer << /Info %s >>",
            ]:
                with self.subTest(title=title, template=template):
                    src = self.write("paper.pdf", b"%PDF-1.7\n" + template % header)
                    self.assertEqual(
                        self.inspect("blind", src, 1)["rules"], {"BLIND.PDF_AUTHOR": 1}
                    )

    def test_xml_namespaces_encodings_and_cdata(self):
        body = (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:d="http://purl.org/dc/elements/1.1/" '
            'xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            "<d:creator><r:Seq><r:li>Anonymous</r:li><r:li><![CDATA[Sample Writer]]></r:li>"
            "</r:Seq></d:creator></x:xmpmeta>"
        )
        wrapped = '<?xpacket begin="\ufeff"?>' + body + '<?xpacket end="w"?>'
        for encoding, bom in (
            ("utf-8", b""),
            ("utf-16-le", b""),
            ("utf-16-be", b""),
            ("utf-16-le", b"\xff\xfe"),
            ("utf-16-be", b"\xfe\xff"),
        ):
            for compress in (False, True):
                with self.subTest(encoding=encoding, bom=bom, compress=compress):
                    raw = bom + wrapped.encode(encoding)
                    data = xmp(zlib.compress(raw)) if compress else xmp(raw, b"")
                    result = self.inspect("blind", self.write("main.pdf", data), 1)
                    self.assertEqual(result["rules"], {"BLIND.PDF_AUTHOR": 1})

    def test_equivalent_fields_and_unrelated_namespace(self):
        packet = (
            b'<doc xmlns:p="http://ns.adobe.com/pdf/1.3/" xmlns:t="http://ns.adobe.com/xap/1.0/" '
            b'xmlns:dc="urn:other" p:Producer="/home/tester/file">'
            b"<dc:creator>Unrelated Text</dc:creator><t:CreatorTool>Sample Writer</t:CreatorTool></doc>"
        )
        src = self.write("main.pdf", xmp(zlib.compress(packet)))
        self.assertEqual(
            self.inspect("blind", src, 1)["rules"],
            {"BLIND.PATH": 1, "BLIND.PDF_CREATOR": 1},
        )

    def test_stream_bytes_are_opaque_until_declared_end(self):
        raw = (
            b'<creator xmlns="http://purl.org/dc/elements/1.1/">'
            b"<![CDATA[Sample endstream endobj Writer]]></creator>"
        )
        report = self.inspect("blind", self.write("main.pdf", xmp(raw, b"")), 1)
        self.assertEqual(report["rules"], {"BLIND.PDF_AUTHOR": 1})

    def test_utf16_declaration_without_wrapper(self):
        for encoding in ("utf-16-le", "utf-16-be"):
            raw = (
                '<?xml version="1.0" encoding="UTF-16"?>'
                '<info xmlns:tool="http://ns.adobe.com/xap/1.0/" tool:CreatorTool="Sample Writer"/>'
            ).encode(encoding)
            report = self.inspect(
                "blind", self.write("main.pdf", xmp(zlib.compress(raw))), 1
            )
            self.assertEqual(report["rules"], {"BLIND.PDF_CREATOR": 1})

    def test_unparseable_xmp(self):
        for malformed in (
            b"<broken>",
            b"<d:creator>missing end",
            b"<xml><a></xml>",
            b"\xff\xfe<",
        ):
            for packet in (xmp(malformed, b""), xmp(zlib.compress(malformed))):
                report = self.inspect("blind", self.write("main.pdf", packet))
                self.assertEqual(report["rules"], {"BLIND.XMP_XML": 1})
                self.assertEqual(report["counts"]["SKIP"], 1)
                self.assertIn("XML", report["findings"][0]["message"])

    def test_new_report_inside_scanned_tree(self):
        project = self.base / "tiny"
        project.mkdir()
        self.write(
            "tiny/main.tex",
            r"\begin{tabular}{lr} Method & F1 \\ A & 1 \\ \end{tabular}",
        )
        self.write("tiny/plot.png", (PUBLIC / "plot.png").read_bytes())
        (project / "nested").mkdir()
        alias = self.base / "alias"
        alias.symlink_to(project / "nested", target_is_directory=True)
        before = sorted(project.rglob("*"))
        for command in ("blind", "tables", "figs", "check"):
            for parent in (project, project / "nested", alias, alias / "new" / "sub"):
                with self.subTest(command=command, parent=parent):
                    for flags in ([], ["--force"]):
                        self.inspect(
                            command, project, 2, "--out", parent / "report.json", *flags
                        )
                        self.assertEqual(before, sorted(project.rglob("*")))
            self.inspect(command, project, 0, "--out", self.base / (command + ".json"))

    def test_directory_file_errors_are_local(self):
        source = self.write(
            "z.tex",
            r"\author{Writer}\begin{tabular}{lr} Model & Acc \\ A & 85 \\ \end{tabular}",
        )
        empty = self.write("a.tex", "")
        bad = self.write("b.tex", b"\xe9")
        broken = self.write("c.svg", "<svg>")
        self.write("d.bib", "@misc{bad")
        self.write("e.bib", "## topic\n@misc{good,title={Placeholder}}")
        self.write("z.png", (PUBLIC / "plot.png").read_bytes())
        for cmd, code, rule, skipped in [
            ("blind", 1, "BLIND.AUTHOR", {"a.tex", "b.tex"}),
            ("tables", 0, "TABLE.COLUMNS", {"a.tex", "b.tex"}),
            ("figs", 0, "FIG.DPI", {"c.svg"}),
            ("check", 1, "CITE.UNVERIFIED", {"a.tex", "b.tex", "c.svg", "d.bib"}),
        ]:
            result = self.inspect(cmd, self.base, code)
            self.assertIn(rule, result["rules"])
            issues = [x for x in result["findings"] if x["rule"] == "INPUT.FILE"]
            self.assertEqual({x["file"] for x in issues}, skipped)
            self.assertTrue(all(x["status"] == "SKIP" and x["message"] for x in issues))
            self.assertNotIn(source.name, {x["file"] for x in issues})
            self.inspect(cmd, broken if cmd == "figs" else bad, 2)
            if cmd != "figs":
                self.inspect(cmd, empty, 2)

    def test_bibliography_notes_and_plain_citations(self):
        src = "## madora\n# notes 2024\n% 2020\nBibliography: selected related work\n@misc{a,title={Sample}}\nGeneral background papers\n@misc{b,title={More}}"
        result = self.inspect("cite", self.write("refs.bib", src), 1)
        self.assertEqual(result["counts"]["unverified"], 2)
        for line in [
            "A Study (2021)",
            "10.1234/abcd",
            "Writer, A. Title of work",
            "Writer — Example title",
        ]:
            self.inspect("cite", self.write("refs.bib", src + "\n" + line), 2)

    def test_publication_switches(self):
        switches = [
            r"\iclrfinalcopy",
            r"\aclfinalcopy",
            r"\cvprfinalcopy",
            r"\eccvfinalcopy",
            r"\aaai",
            r"\usepackage[nonatbib, final]{neurips_2025}",
            r"\usepackage[final]{nips_2017}",
            r"\usepackage[accepted]{icml2025}",
            r"\usepackage[camera-ready]{cvpr}",
            r"\usepackage[preprint]{neurips_2024}",
        ]
        src = self.write("paper.tex", "\n".join(switches))
        self.assertEqual(
            self.inspect("blind", src, 1)["rules"], {"BLIND.FINAL": len(switches)}
        )
        src = self.write(
            "paper.tex",
            "% "
            + "\n% ".join(switches)
            + "\n"
            + r"\usepackage[final]{graphicx}\usepackage[review]{neurips_2025}",
        )
        self.assertEqual(self.inspect("blind", src)["rules"], {"BLIND.CLEAR": 1})
        self.assertEqual(
            self.inspect(
                "blind", self.write("paper.tex", r"\usepackage[preprint]{icml2025}")
            )["counts"]["WARN"],
            1,
        )

    def test_identity_blocks(self):
        for text in [
            "\\author[1]{\n"
            + r"\textbf{Sample~Writer} \\ Second \And Third \AND Fourth\footnotemark[1]"
            + "\n}",
            r"\author{Anonymous \\ \texttt{Writer}}",
            r"\author{Real Name \custom{hidden}}",
            r"\author{Anonymous\thanks{A helper}}",
            r"\icmlauthor{Writer}{lab}",
            r"\icmlaffiliation{key}{Lab}",
            r"\institute{Sample University}",
            r"\affiliation{Sample}",
            r"\address{City}",
        ]:
            with self.subTest(text=text):
                report = self.inspect("blind", self.write("draft.tex", text), 1)
                self.assertNotIn("BLIND.MACRO", report["rules"])
        text = r"""\author[1]{\textbf{Anonymous~Author(s)} \\[2pt]
            Paper under double-blind review \And \texttt{anonymous@example.com} \footnotemark[2]}
            \icmlauthor{Anonymous Authors}{placeholder}
            \icmlaffiliation{key}{Anonymous University} email@anonymous.org anon.email"""
        self.assertEqual(
            self.inspect("blind", self.write("draft.tex", text))["rules"],
            {"BLIND.CLEAR": 1},
        )

    def test_template_exclusion_and_explicit_scan(self):
        self.write("main.tex", r"\author{Anonymous}")
        for ext in ("sty", "cls", "bst"):
            src = self.write("conference." + ext, "??????")
            self.inspect("blind", src, 1)
        for cmd in ("check", "blind"):
            report = self.inspect(cmd, self.base)
            self.assertEqual({x["file"] for x in report["findings"]}, {"main.tex"})

    def test_embedded_metadata_and_latin_names(self):
        source = ANON + b"2 0 obj << /Subtype /Form /PTEX.InfoDict 194 0 R >> endobj\n"
        for value in [
            b"(Fran\xe7ois M\xfcller)",
            rb"(Fran\347ois M\374ller)",
            b"<4672616ee76f6973>",
        ]:
            data = (
                source
                + b"194 0 obj << /Author "
                + value
                + b" /Creator (Matplotlib) >> endobj\ntrailer << /Info 1 0 R >>"
            )
            report = self.inspect("blind", self.write("file.pdf", data), 1)
            self.assertEqual(report["rules"], {"BLIND.PDF_AUTHOR": 1})
            self.assertIn("/PTEX.InfoDict object 194", report["findings"][0]["message"])
        for field, rule in [
            (b"/Creator (Sample Writer)", "BLIND.PDF_CREATOR"),
            (b"/Producer (Sample Writer)", "BLIND.PDF_PRODUCER"),
            (b"/Producer (/home/sample/file)", "BLIND.PATH"),
        ]:
            data = (
                ANON
                + b"3 0 obj << /Subtype /Form /PTEX.InfoDict << "
                + field
                + b" >> >> endobj\ntrailer << /Info 1 0 R >>"
            )
            self.assertEqual(
                self.inspect("blind", self.write("file.pdf", data), 1)["rules"],
                {rule: 1},
            )

    def test_indirect_author_value_and_literal_font_tag(self):
        data = (
            ANON
            + b"3 0 obj << /Author 4 0 R /Title (/Subtype /Type3) >> endobj\n4 0 obj (Sample Writer) endobj\ntrailer << /Info 1 0 R >>"
        )
        result = self.inspect("check", self.write("embedded.pdf", data), 1)
        self.assertIn("BLIND.PDF_AUTHOR", result["rules"])
        self.assertNotIn("FIG.PDF_TYPE3_FONT", result["rules"])

    def test_drawing_payload_is_not_metadata(self):
        data = (
            ANON
            + b"3 0 obj << /Length 42 0 R >>stream\n/Author (Visible text) /Info << /Author (Text) >>\nendstream\nendobj\ntrailer << /Info 1 0 R >>"
        )
        self.assertEqual(
            self.inspect("blind", self.write("file.pdf", data))["rules"],
            {"BLIND.CLEAR": 1},
        )

    def test_dora_style_mean_with_parameter_count(self):
        src = r"""\begin{tabular}{@{}>{\bfseries}p{2cm}!{\hspace{2pt}}m{1cm}|S[table-format=2.1]r<{ }r@{}}
        Method\_ID & \# \textbf{Params (\%)} & \textbf{Task\_A} & B\&C & \textbf{Avg.}\\ \midrule
        A\&B & 4.5 & 74.0 & 76.0 & 75.0\\
        \ours~(Ours) & 4.6 & 75.0 & 77.0 & \textbf{76.1}\\ \bottomrule
        \end{tabular}"""
        report = self.inspect("tables", self.write("scores.tex", src), 1)
        self.assertEqual(
            [x["status"] for x in report["findings"] if x["rule"] == "TABLE.AVG"],
            ["PASS", "FAIL"],
        )

    def test_transformer_style_and_runner_up(self):
        for fmt in (r"{\bf +95}", r"{\bfseries +95}", r"\mathbf{+95}", r"\textbf{+95}"):
            text = r"""\begin{tabular}{c|c|c}\hline
            {\bf Parser} & {\bf Training} & {\bf WSJ 23 F1} \\
            A \& B \cite{study} & full & MARK$^\dagger$ \\
            \specialrule{1pt}{-1pt}{0pt}
            B & full & 92* \\ C & full & \uline{88} \\ D & full & -80 \\ E & full & -80 \\
            \end{tabular}""".replace("MARK", fmt)
            result = self.inspect("tables", self.write("rank.tex", text), 1)
            self.assertEqual(
                result["rules"], {"TABLE.COLUMNS": 1, "TABLE.UNDERLINE": 1}
            )
            bad = self.inspect(
                "tables", self.write("rank.tex", text.replace("+95", "85")), 1
            )
            self.assertIn("TABLE.BOLD", bad["rules"])
            for tie in ("92", "95"):
                tied = self.inspect(
                    "tables", self.write("rank.tex", text.replace("88", tie))
                )
                self.assertIn("TABLE.TIE", tied["rules"])

    def test_type3_aggregation_and_other_fonts(self):
        fonts = b"%PDF-1.7\n"
        for i, kind in enumerate([b"Type3"] * 60 + [b"Type1", b"TrueType"], 1):
            fonts += b"%d 0 obj << /Subtype /%s /FontDescriptor %d 0 R >> endobj\n" % (
                i,
                kind,
                i + 100,
            )
            fonts += b"%d 0 obj << /Type /FontDescriptor >> endobj\n" % (100 + i)
        report = self.inspect("figs", self.write("fonts.pdf", fonts))
        self.assertEqual(report["rules"]["FIG.PDF_TYPE3_FONT"], 1)
        self.assertEqual(report["rules"]["FIG.PDF_FONT"], 2)
        item = next(x for x in report["findings"] if x["rule"] == "FIG.PDF_TYPE3_FONT")
        self.assertEqual(item["count"], 60)
        self.assertEqual(item["status"], "WARN")
        self.assertIn("pdf.fonttype=42", item["message"])

    def test_indirect_length_not_consumed_as_bytes(self):
        from unittest.mock import patch

        from paper_preflight import pdf_lex

        for entry, expected in [
            (b"42 0 R", None),
            (b"42 % note\n1 R", None),
            (b"42", 42),
        ]:
            source = (
                b"1 0 obj << /Length "
                + entry
                + b" >>stream\n"
                + b"a" * 42
                + b"\nendstream\nendobj"
            )
            with patch.object(
                pdf_lex, "stream_bounds", wraps=pdf_lex.stream_bounds
            ) as call:
                obj = next(pdf_lex.indirect_objects(source))
                self.assertEqual(call.call_args.args[2], expected)
                self.assertEqual(obj.stream, b"a" * 42)

    def test_platform_owners(self):
        for url, handle in [
            ("https://huggingface.co/ExampleLab/model", "ExampleLab"),
            ("https://huggingface.co/datasets/ExampleLab/sample", "ExampleLab"),
            ("https://huggingface.co/spaces/ExampleLab/demo", "ExampleLab"),
            ("https://orcid.org/0000-0000-0000-0000", "0000-0000-0000-0000"),
            (
                "https://scholar.google.com/citations?hl=en&user=ExampleLab",
                "ExampleLab",
            ),
            ("https://openreview.net/profile?id=~ExampleLab1", "~ExampleLab1"),
        ]:
            src = self.write("profile.md", url)
            allowed = self.write("allowed", url)
            self.assertEqual(self.inspect("blind", src)["counts"]["WARN"], 1)
            for selector in ("--deny-name", "--deny-handle"):
                result = self.inspect(
                    "blind", src, 1, selector, handle, "--allowlist", allowed
                )
                self.assertEqual(result["counts"]["FAIL"], 1)
        self.assertEqual(
            self.inspect(
                "blind",
                self.write("profile.md", "https://openreview.net/forum?id=example"),
            )["counts"]["WARN"],
            0,
        )

    def test_quiet_and_markdown(self):
        paper = self.write(
            "Secret|[x](private).tex",
            r"\author{Writer}\begin{tabular}{lr} Method & Acc \\ A & 8 \\ \end{tabular}",
        )
        refs = self.write("Secret.bib", "@misc{SecretKey,title={SecretTitle}}")
        plot = self.write("Secret.png", (PUBLIC / "plot.png").read_bytes())
        for command, source in [
            ("check", paper),
            ("tables", paper),
            ("blind", paper),
            ("cite", refs),
            ("figs", plot),
        ]:
            report = self.base / (command + ".md")
            for quiet in ("--quiet", "-q"):
                output = self.output(
                    0,
                    command,
                    source,
                    quiet,
                    "--out",
                    report,
                    "--format",
                    "md",
                    "--force",
                )
                self.assertEqual(len(output.splitlines()), 1)
                self.assertNotIn("Secret", output)
                content = report.read_text()
                self.assertIn(
                    "| Status | Module | Rule | Location | Message |", content
                )
                self.assertIn("Secret", content)
                if source == paper:
                    self.assertIn(r"Secret\|\[x\]", content)
            summary = self.output(
                0, command, source, "--summary-only", "--format", "md"
            )
            self.assertIn("| Status | Count |", summary)
            self.assertNotIn("Secret", summary)
            self.assertNotIn("Location", summary)
            for quiet in ("-q", "--quiet"):
                self.output(2, command, source, quiet, "--out", report)
                self.output(
                    2, command, source, quiet, "--summary-only", "--out", report
                )

    @unittest.skipUnless(os.name == "posix", "requires a pseudoterminal")
    def test_invalid_cite_on_open_tty(self):
        import pty
        import sys

        exe = os.environ.get("PP_TEST_CLI")
        prefix = [exe] if exe else [sys.executable, "-m", "paper_preflight"]
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        self.assertTrue(os.isatty(slave))
        for flags, expected in [
            (["--mailto", "bad"], "invalid contact address"),
            (["--timeout", "0", "-q"], "timeout must be positive"),
            (["--mailto", "bad", "--summary-only"], "ERROR INPUT_OR_ARGUMENTS"),
            (["--format", "text", "--input-format", "bib"], "Conflicting"),
        ]:
            result = subprocess.run(
                [*prefix, "cite", *flags],
                cwd=self.base if exe else ROOT,
                stdin=slave,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=2,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertIn(expected, result.stderr)

    def test_figure_markdown_namespace(self):
        data = b"%PDF-1.7\n1 0 obj << /Subtype /Type3 >> endobj"
        output = self.output(0, "figs", self.write("type3.pdf", data), "--format", "md")
        self.assertIn("| WARN | FIG | FIG.PDF_TYPE3_FONT |", output)
        rows = output.splitlines()[2:]
        self.assertGreaterEqual(len(rows), 2)
        self.assertEqual({r.split("|")[2].strip() for r in rows}, {"FIG"})

    def test_known_tool_url_and_explicit_denials(self):
        url = "https://github.com/Hopding/pdf-lib"
        for field in ("Producer", "Creator"):
            src = self.write(
                "tool.pdf", f"%PDF-1.7\n1 0 obj << /{field} (pdf-lib ({url})) >> endobj"
            )
            self.assertEqual(self.inspect("blind", src)["rules"], {"BLIND.CLEAR": 1})
            for flag, rule in [
                ("--deny-name", "BLIND.NAME"),
                ("--deny-handle", "BLIND.HANDLE"),
            ]:
                self.assertEqual(
                    self.inspect("blind", src, 1, flag, "Hopding")["rules"], {rule: 1}
                )
        for field, value, rule in [
            ("Producer", "pdf-lib /home/example/project", "BLIND.PATH"),
            ("Author", "pdf-lib (" + url + ")", "BLIND.PDF_AUTHOR"),
        ]:
            src = self.write(
                "check.pdf", f"%PDF-1.7\n1 0 obj << /{field} ({value}) >> endobj"
            )
            self.assertIn(rule, self.inspect("blind", src, 1)["rules"])
        self.assertIn(
            "BLIND.REPO",
            self.inspect("blind", self.write("tool.md", "pdf-lib " + url))["rules"],
        )

    def test_incremental_pdf_histories(self):
        def revision(name):
            return (
                b"1 0 obj << /Author ("
                + name
                + b") >> endobj\ntrailer << /Info 1 0 R >>\n%%EOF\n"
            )

        for names in [
            (b"Sample Writer", b"Anonymous"),
            (b"Anonymous", b"Sample Writer"),
            (b"Writer One", b"Anonymous", b"Writer Two"),
        ]:
            data = b"%PDF-1.7\n" + b"".join(map(revision, names))
            src = self.write("history.pdf", data)
            report = self.inspect("blind", src, 1)
            self.assertEqual(
                report["rules"],
                {"BLIND.PDF_REVISIONS": 1, "BLIND.PDF_AUTHOR": len(names) - 1},
            )
            self.assertEqual(report["counts"]["SKIP"], 1)
            self.assertEqual(report["counts"]["FAIL"], len(names) - 1)
            self.assertIn("FIG.PDF_REVISIONS", self.inspect("figs", src)["rules"])

    def test_incremental_pdf_indirect_and_direct_trailers(self):
        data = b"%PDF-1.7\n1 0 obj << /Author 2 0 R >> endobj\n2 0 obj (First Author) endobj\ntrailer << /Info 1 0 R >>\n%%EOF\n2 0 obj (Anonymous) endobj"
        report = self.inspect("blind", self.write("refs.pdf", data), 1)
        self.assertEqual(
            report["rules"], {"BLIND.PDF_REVISIONS": 1, "BLIND.PDF_AUTHOR": 1}
        )
        data = (
            ANON
            + b"trailer << /Info << /Author (First Writer) >> >>\n%%EOF\n"
            + ANON
            + b"trailer << /Info << /Author (Anonymous) >> >>"
        )
        self.assertIn(
            "BLIND.PDF_AUTHOR",
            self.inspect("blind", self.write("direct.pdf", data), 1)["rules"],
        )

    def test_venue_switch_family(self):
        venues = "emnlp naacl eacl coling aaai cvpr iccv eccv neurips nips icml iclr acl".split()
        switches = (
            [f"\\{v}finalcopy" for v in venues]
            + [f"\\usepackage[final]{{{v}2024}}" for v in venues]
            + [
                r"\usepackage[final]{iclr2024_conference}",
                r"\usepackage[final]{acl_latex}",
                r"\usepackage[final]{naacl_2031_conference}",
            ]
        )
        src = self.write(
            "venue.tex",
            "\n".join(
                switches
                + ["% " + s for s in switches]
                + [r"\usepackage[final]{aclass}", r"\usepackage[review]{emnlp2025}"]
            ),
        )
        self.assertEqual(
            self.inspect("blind", src, 1)["rules"], {"BLIND.FINAL": len(switches)}
        )

    def test_bibliography_banners_and_mixed_lines(self):
        headers = [
            "Exported from Zotero on 2025-03-14",
            "Generated by JabRef 5.12 (2024)",
            "Created by Mendeley on 2024-02-01",
            "Project literature 2025",
            "This is a bibliography. Do not edit.",
        ]
        bib = "\n".join(headers) + "\n@misc{example,title={Example}}"
        self.assertEqual(
            self.inspect("cite", self.write("export.bib", bib), 1)["counts"][
                "unverified"
            ],
            1,
        )
        from paper_preflight.cite.inputs import parse

        for reference in [
            "Writer (2021)",
            "doi:10.1234/test",
            "10.1234/work",
            "arXiv:1706.03762",
            "Writer, A. 2021. Title.",
            "Smith, J. Example study.",
        ]:
            mixed = headers[0] + "\n" + reference + "\n" + bib
            with self.assertRaisesRegex(ValueError, "BibTeX line 2:"):
                parse(mixed, "bib")
            self.inspect("cite", self.write("mixed.bib", mixed), 2)

    def test_repeat_and_width_tables(self):
        rows = r"""\textsc{Method} & \sc{Acc} & F1 & Avg.\\
        A & \textbf{80} & 90 & 85 \\
        B & 70 & 80 & 75 \\"""
        for env, spec in [
            ("tabular", r"{l*{3}{c}}"),
            ("tabular*", r"{\textwidth}[t]{@{\extracolsep{\fill}}l*{3}{r}}"),
            ("tabularx", r"{0.95\linewidth}{lXXX}"),
            ("tabularx", r"{\linewidth}{l*{3}{>{\centering}X}}"),
            ("tabulary", r"{\textwidth}{LCRJ}"),
            ("tabular", r"{*{2}{*{2}{c}}}"),
        ]:
            with self.subTest(env=env, spec=spec):
                table = (
                    "\\begin{" + env + "}" + spec + "\n" + rows + "\n\\end{" + env + "}"
                )
                result = self.inspect("tables", self.write("styled.tex", table))
                self.assertEqual(result["rules"]["TABLE.AVG"], 2)
                self.assertIn("TABLE.COLUMNS", result["rules"])
                bad = table.replace("{80}", "{60}")
                result = self.inspect("tables", self.write("styled.tex", bad), 1)
                self.assertEqual(
                    [
                        (x["rule"], x["line"])
                        for x in result["findings"]
                        if x["status"] == "FAIL"
                    ],
                    [("TABLE.AVG", 3), ("TABLE.BOLD", 3)],
                )

    def test_repeat_bounds_and_malformed_preambles(self):
        from paper_preflight.tables import column_count

        self.assertEqual(column_count("*{100}{c}"), 100)
        for spec in (
            "*{101}{c}",
            "*{0}{l}",
            "*{100}{*{100}{l}}",
            "*{" + "9" * 5000 + "}{c}",
            "*{2}",
            "*{n}{l}",
        ):
            self.assertIsNone(column_count(spec))
            table = r"\begin{tabular}{" + spec + r"}M & Acc \\ A & 2 \\ \end{tabular}"
            self.assertIn(
                "TABLE.SPEC",
                self.inspect("tables", self.write("limits.tex", table))["rules"],
            )
        table = r"\begin{tabularx}{lXX}A & B & C \\ \end{tabularx}"
        self.assertIn(
            "TABLE.SYNTAX",
            self.inspect("tables", self.write("syntax.tex", table))["rules"],
        )

    def test_bilingual_ci_and_terminal_preview(self):
        blocks = []
        for name in ("README.md", "README_CN.md"):
            doc = (ROOT / name).read_text(encoding="utf8")
            workflow, preview = [
                doc.split("\x60\x60\x60" + lang + "\n", 1)[1]
                .split("\x60\x60\x60", 1)[0]
                .splitlines()
                for lang in ("yaml", "console")
            ]
            self.assertIn(len(workflow), range(8, 11))
            self.assertIn(len(preview), range(5, 9))
            self.assertIn("check paper/ --strict --summary-only", workflow[-1])
            self.assertIn(
                "paper_preflight-" + paper_preflight.__version__, workflow[-2]
            )
            for code in (
                "FAIL BLIND.PDF_AUTHOR",
                "FAIL TABLE.AVG",
                "WARN FIG.PDF_TYPE3_FONT",
            ):
                self.assertTrue(any(line.startswith(code) for line in preview))
            blocks.append((workflow, preview))
        self.assertEqual(*blocks)

    def test_compressed_info_and_embedded_form(self):
        entries = [
            (11, b"<< /Type /XObject /Subtype /Form /PTEX.InfoDict 12 0 R >>"),
            (12, b"<< /Author (Sample Writer) /Creator (pdfTeX) >>"),
            (13, b"[1 2 3]"),
            (14, b"(not a dictionary /Author \\(text\\))"),
            (15, b"<< /Type /Font /Subtype /Type3 >>"),
            (16, b"<< /Type /Page /MediaBox [0 0 144 144] >>"),
            (17, b"<< /Subtype /Image /Width 600 /Height 600 >>"),
            (18, b"<< /Type /FontDescriptor >>"),
        ]
        for filters in (b"/Filter /FlateDecode", b"/Filter [/FlateDecode]"):
            src = self.write(
                "embedded.pdf",
                ANON
                + object_stream(entries, filters=filters)
                + b"trailer << /Info 1 0 R >>",
            )
            result = self.inspect("check", src, 1)
            self.assertEqual(
                result["rules"],
                {
                    "BLIND.PDF_AUTHOR": 1,
                    "FIG.PDF_TYPE3_FONT": 1,
                    "FIG.PDF_FONT": 1,
                    "FIG.PDF_IMAGE": 1,
                },
            )
            self.assertIn("/PTEX.InfoDict object 12", result["findings"][0]["message"])
            self.assertEqual(
                self.inspect("blind", src, 1)["rules"], {"BLIND.PDF_AUTHOR": 1}
            )
            self.assertEqual(self.inspect("figs", src)["rules"]["FIG.PDF_IMAGE"], 1)
            summary = self.inspect("check", src, 1, "--summary-only")
            self.assertEqual(set(summary), {"counts", "rules"})

    def test_check_decodes_object_stream_once(self):
        from unittest.mock import patch

        from paper_preflight.pdf_streams import DecodeBudget

        calls = []
        original = DecodeBudget.decode

        def record(self, packet, compressed):
            calls.append(compressed)
            return original(self, packet, compressed)

        data = ANON + object_stream(
            [(8, b"<< /Title (/Subtype /Image /Type /FontDescriptor) >>")]
        )
        with patch.object(DecodeBudget, "decode", record):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    main(
                        ["check", str(self.write("once.pdf", data)), "--format", "json"]
                    ),
                    0,
                )
        self.assertEqual(calls, [True])
        rules = json.loads(out.getvalue())["rules"]
        self.assertNotIn("FIG.PDF_FONT", rules)
        self.assertNotIn("FIG.PDF_IMAGE", rules)
        self.assertIn("FIG.PDF_NO_IMAGE", rules)

    def test_compressed_authors_tools_and_revisions(self):
        for field, rule in [
            (b"Author", "BLIND.PDF_AUTHOR"),
            (b"Creator", "BLIND.PDF_CREATOR"),
            (b"Producer", "BLIND.PDF_PRODUCER"),
        ]:
            stream = object_stream([(6, b"<< /" + field + b" (Sample Writer) >>")])
            src = self.write(
                "main.pdf", b"%PDF-1.5\n" + stream + b"trailer << /Info 6 0 R >>"
            )
            self.assertEqual(self.inspect("blind", src, 1)["rules"], {rule: 1})
            duplicate = (
                stream + b"6 0 obj << /" + field + b" (Sample Writer) >> endobj\n"
            )
            self.assertEqual(
                self.inspect("blind", self.write("copy.pdf", ANON + duplicate), 1)[
                    "rules"
                ],
                {rule: 1, "BLIND.PDF_REVISIONS": 1},
            )
        data = b"%PDF-1.5\n" + object_stream(
            [
                (
                    6,
                    b"<< /Author <416e6f6e796d6f7573> /Producer (Matplotlib) /Title (nested (>>)) >>",
                )
            ]
        )
        self.assertEqual(
            self.inspect("blind", self.write("anon.pdf", data))["rules"],
            {"BLIND.CLEAR": 1},
        )

    def test_objstm_invalid_controls_do_not_discard_other_fields(self):
        entries = [
            (3, b"<< /Author (Hidden Writer) >>"),
            (4, b"<< /Author (Anonymous) >>"),
        ]
        for opts in [
            dict(count=0),
            dict(count=10001),
            dict(count=1),
            dict(first=-1),
            dict(first=0),
            dict(first=5000),
            dict(index=b"3 0 4 0 "),
            dict(index=b"3 0 4 999 "),
            dict(index=b"3 1 4 5 "),
            dict(index=b"3 0 3 2 "),
            dict(index=b"3 0 4 -1 "),
            dict(index=b"3 zero 4 4 "),
            dict(index=b"3 0 4 10 "),
            dict(index=b"9" * 5000 + b" 0 4 4 "),
            dict(filters=b"/Filter [/ASCII85Decode /FlateDecode]"),
            dict(filters=b"/Filter /FlateDecode /DecodeParms << /Predictor 12 >>"),
            dict(filters=b"/Filter /LZWDecode"),
            dict(filters=b""),
            dict(payload=b"bad"),
            dict(payload=zlib.compress(b"invalid")[:-2]),
        ]:
            with self.subTest(options=list(opts)):
                src = self.write("invalid.pdf", ANON + object_stream(entries, **opts))
                result = self.inspect("blind", src)
                self.assertEqual(result["rules"], {"BLIND.PDF_COMPRESSED": 1})
                self.assertEqual(result["counts"]["SKIP"], 1)
        encrypted = ANON + object_stream(entries) + b"trailer << /Encrypt 99 0 R >>"
        self.assertEqual(
            self.inspect("blind", self.write("encrypted.pdf", encrypted))["rules"],
            {"BLIND.PDF_ENCRYPTED": 1, "BLIND.PDF_COMPRESSED": 1},
        )
        data = (
            ANON
            + object_stream(entries, count=0)
            + b"8 0 obj << /Author (Visible Writer) >> endobj\n"
        )
        self.assertEqual(
            self.inspect("blind", self.write("mixed.pdf", data), 1)["rules"],
            {"BLIND.PDF_AUTHOR": 1, "BLIND.PDF_COMPRESSED": 1},
        )

    def test_cumulative_pdf_decode_budget(self):
        cap = 4 * 1024 * 1024

        def padded(size, key=3, container=50):
            return object_stream(
                [(key, b"<< /Producer (pdfTeX) >>".ljust(size - 5, b" "))],
                container=container,
            )

        for amount, expected in [(cap, 0), (cap + 1, 1)]:
            data = ANON + padded(amount)
            result = self.inspect("check", self.write("limit.pdf", data))
            for module in ("BLIND", "FIG"):
                self.assertEqual(
                    result["rules"].get(module + ".PDF_COMPRESSED", 0), expected
                )
        double = ANON + padded(cap // 2) + padded(cap // 2 + 1, 4, 51)
        self.assertIn(
            "BLIND.PDF_COMPRESSED",
            self.inspect("blind", self.write("two.pdf", double))["rules"],
        )
        shared = ANON + padded(cap - 5) + xmp(zlib.compress(XML))[len(ANON) :]
        self.assertEqual(
            self.inspect("check", self.write("shared.pdf", shared))["rules"].get(
                "BLIND.XMP_LIMIT"
            ),
            1,
        )

    def test_flat_subheader_ranking_and_summary(self):
        for separator in (r"\cmidrule(lr){2-3}", r"\cmidrule{2-3}", r"\cline{2-3}"):
            table = r"""\begin{tabular}{lcc}
            \toprule
            \multirow{2}{*}{\textbf{Method}} & \multicolumn{2}{c}{Scores} \\
            SEP
            & Acc & Loss \\
            \midrule
            A & \textbf{82.0} & \underline{2.00} \\
            B & 84.00 & \textbf{1.00} \\
            \midrule
            Avg. & 84.0 & 1.50 \\
            \bottomrule\end{tabular}""".replace("SEP", separator)
            r = self.inspect("tables", self.write("rank.tex", table), 1)
            self.assertEqual(
                r["rules"],
                {
                    "TABLE.COLUMNS": 1,
                    "TABLE.BOLD": 1,
                    "TABLE.AVG": 2,
                    "TABLE.PRECISION": 1,
                },
            )
            self.assertEqual(
                sorted(x["line"] for x in r["findings"] if x["status"] == "FAIL"),
                [7, 10],
            )
            fixed = (
                table.replace(r"\textbf{82.0}", "82.0")
                .replace("84.00", r"\textbf{84.0}")
                .replace("Avg. & 84.0", "Avg. & 83.0")
            )
            self.assertEqual(
                self.inspect("tables", self.write("fixed.tex", fixed))["counts"][
                    "FAIL"
                ],
                0,
            )
            bad = fixed.replace(r"\underline{2.00}", "2.00").replace(
                r"\textbf{1.00}", r"\underline{1.00}"
            )
            self.assertIn(
                "TABLE.UNDERLINE",
                self.inspect("tables", self.write("bad.tex", bad), 1)["rules"],
            )
            short = fixed.replace("& 2.00", "").replace(r"& \underline{2.00}", "")
            self.assertIn(
                "TABLE.COLUMNS",
                self.inspect("tables", self.write("short.tex", short), 1)["rules"],
            )

    def test_grouped_header_backfill_and_real_style(self):
        table = r"""\begin{tabular*}{\textwidth}{l*{4}{c}}
        \sc{Model} & PARAM & \multicolumn{2}{c}{Task suite} & \multirow{2}{*}{Avg.}\\
        \cmidrule(lr){3-4}
        & & F1 & BLEU & \\
        \midrule
        A & 3.4M & 80.0\textsubscript{$\pm$.2} & 90.0 & 85.0 \\
        B & 7.2M & \textbf{90.0} & 92.0 & 92.0 \\
        \end{tabular*}"""
        for param in (r"\multirow{2}{*}{Params}", r"\textbf{Parameters}"):
            r = self.inspect(
                "tables", self.write("mean.tex", table.replace("PARAM", param)), 1
            )
            self.assertEqual(
                r["rules"], {"TABLE.COLUMNS": 1, "TABLE.AVG": 2, "TABLE.DIRECTION": 1}
            )
            self.assertEqual(
                [x["line"] for x in r["findings"] if x["status"] == "FAIL"], [7]
            )

    def test_grouped_header_uncertainty_and_merged_body(self):
        prefix = r"\begin{tabular}{lcc} & \multicolumn{2}{c}{Scores} \\ & Acc & F1 \\ \midrule "
        row = r"A & 1 & 2 \\ "
        for cell in (r"\multirow{2}{*}{A} & 1 & 2", r"A & \multicolumn{2}{c}{2}"):
            table = prefix + cell + r" \\ \midrule " + row + r"\end{tabular}"
            self.assertEqual(
                self.inspect("tables", self.write("merged.tex", table))["rules"],
                {"TABLE.MACRO": 1, "TABLE.COLUMNS": 1},
            )
        for broken in [
            prefix.replace("{2}", "{3}"),
            prefix.replace("& F1", ""),
            prefix.replace("Acc", r"\unknown{A}"),
            prefix.replace("Acc", "87.0"),
            prefix.replace(r"\midrule", ""),
        ]:
            table = broken + row + r"\end{tabular}"
            self.assertEqual(
                self.inspect("tables", self.write("unknown.tex", table))["rules"],
                {"TABLE.HEADER": 1},
            )

    def test_workshop_and_class_options(self):
        switches = [
            r"\documentclass[final]{neurips_2025}",
            r"\usepackage[final]{neurips_2025_ml4ps}",
            r"\documentclass[11pt, final]{emnlp2026-workshop}",
            r"\usepackage[accepted]{icml2025_track}",
        ]
        safe = [
            r"\documentclass[final]{article}",
            r"\usepackage[final]{neurips_extra}",
            r"\usepackage[review]{neurips_2025_ml4ps}",
            r"\documentclass[final]{acl2025_extra_more}",
        ]
        src = self.write(
            "classes.tex", "\n".join(switches + safe + ["% " + x for x in switches])
        )
        self.assertEqual(
            self.inspect("blind", src, 1)["rules"], {"BLIND.FINAL": len(switches)}
        )

    def test_release_and_privacy_contract(self):
        self.assertEqual(paper_preflight.__version__, "1.2.0")
        skill = (ROOT / "skills/paper-preflight/SKILL.md").read_text(encoding="utf8")
        for token in (
            "429",
            "unverified",
            "timeout",
            "--offline-fixture",
            "cite --summary-only",
            "--quiet",
            "FIG.PDF_TYPE3_FONT",
            "--deny-name",
            "--deny-handle",
            "--allowlist",
            "--higher-is-better",
            "--lower-is-better",
            "1.2.0",
        ):
            self.assertIn(token, skill)
        summary = self.inspect(
            "cite",
            PUBLIC / "dora.bib",
            0,
            "--offline-fixture",
            PUBLIC / "dora.json",
            "--summary-only",
        )
        self.assertEqual(set(summary), {"counts"})
        self.assertEqual(summary["counts"]["review"], 1)

    def test_runtime_function_annotations(self):
        for path in Path(paper_preflight.__file__).parent.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                self.assertIsNotNone(node.returns, (path.name, node.name))
                args = node.args
                for arg in [
                    *args.posonlyargs,
                    *args.args,
                    *args.kwonlyargs,
                    args.vararg,
                    args.kwarg,
                ]:
                    if arg and arg.arg not in ("self", "cls"):
                        self.assertIsNotNone(
                            arg.annotation, (path.name, node.name, arg.arg)
                        )


if __name__ == "__main__":
    unittest.main()
