# Paper Preflight

[![CI](https://github.com/xshengrui/paper-preflight/actions/workflows/ci.yml/badge.svg)](https://github.com/xshengrui/paper-preflight/actions/workflows/ci.yml)

**揪出 AI 编造假引用** · 排查双盲身份泄露 · 复算 LaTeX 表格均值、核对加粗 · 检查配图 DPI 和 Type 3 字体

投稿前运行 `paper-preflight check paper/ --strict --summary-only`。默认离线，未发表稿件留在本地。CI 可按退出码拦截问题，也能看到跳过了多少项检查。

| 为什么值得下载？ | 直接问 AI 需要提供 | Paper Preflight 检查什么 |
|---|---|---|
| **揪出 AI 编造假引用** | 待核引用和可信书目记录 | DOI 格式错误、Crossref 404、标题或一作张冠李戴、年份或会议届次错配（如 `CVPR '15` 与 `CVPR '16`），可选 OpenAlex 标题反查 |
| **排查双盲身份泄露** | 稿件片段和元数据 | TeX、PDF 元数据及嵌入子图中的姓名，以及模板终稿开关 |
| **核对 LaTeX 表格** | 数值与排名规则 | 按展示值复算均值，指标方向明确时核对最优值加粗和次优值下划线 |
| **检查配图** | 像素、印刷尺寸和字体信息 | 目标栏宽下的有效 DPI，以及 PDF 中的 Type 3 字体 |

**引用核验默认离线。** `cite` 可检查标识符格式、回放本地快照。仅对公开文献使用 `cite --online`，显式开启 Crossref 或 arXiv 查询。缺少标识符时，另加 `--enable-title-lookup` 才会向 OpenAlex 发送标题和年份。404 或字段错配值得复核，单凭这些信号无法断定文献虚构或出自 AI。

[English](README.md) · Python 3.9+ · MIT · 运行时零第三方依赖

## 在公开论文中实际检出了什么

- **[LoRA PDF](https://arxiv.org/pdf/2106.09685v2)** — 嵌入子图的 `/PTEX.InfoDict` 仍藏有实名。[源码](https://arxiv.org/src/2106.09685v2) `expt.tex:188` 还命中同列双加粗，**91.7** 与 **91.6** 均用了粗体。
- **[DoRA 源码](https://arxiv.org/src/2402.09353v6)** — LLaVA 表两行均值有出入。按展示值复算为 **66.9857、67.7**，表中写作 **66.9、67.6**，改表前需核对舍入方式。
- **[5 篇 arXiv 论文](AUDIT_PREP.md)** — 仅用 Python 标准库解压 **74 个 `/ObjStm` 对象流**。每份 PDF 的 Type 3 字体告警合并为一条，并提示 Matplotlib 可设 `pdf.fonttype=42`。

![从投稿文件到四项检查和本地报告](assets/architecture.png)

## 从公开样例开始

使用 Git 和 pip 从 GitHub 直接安装。

```sh
pip install "git+https://github.com/xshengrui/paper-preflight.git"
```

解压源码包，进入根目录并启用虚拟环境。前两项检查通过，最后的综合样例特意保留了低分辨率图片、身份泄漏等问题。

```sh
python -m pip install .
paper-preflight --version
python -m paper_preflight figs benchmark/plot.png --strict
paper-preflight cite benchmark/dora.bib --offline-fixture benchmark/dora.json --strict
paper-preflight check benchmark --offline-fixture benchmark/dora.json --strict --summary-only
```

综合结果为 **27 PASS、8 FAIL、4 WARN、12 SKIP**，退出码 1。统计单位是检查结果，包含成功的测量。完全离线可在发行目录执行 `python -m pip install --no-index dist/paper_preflight-1.2.0-py3-none-any.whl`。wheel 包含命令、技能、双语 README 和架构图，源码包另含测试和样例。从源码安装时构建工具可能需要下载 setuptools。

## 快速接入 PR 检查

把校验过的 wheel 放在论文仓库的 `tools/`，投稿文件放在 `paper/`。将下面的工作流保存为 `.github/workflows/preflight.yml`。请选用获准接触稿件的运行环境。摘要模式限制日志内容，检出代码的运行环境仍可读取文件。

```yaml
name: Paper preflight
on: [pull_request]
permissions: {contents: read}
jobs:
  manuscript:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 -m venv .pp && .pp/bin/python -m pip install --no-index tools/paper_preflight-1.2.0-py3-none-any.whl
      - run: .pp/bin/paper-preflight check paper/ --strict --summary-only
```

## 终端实跑预览

以下为本地运行并筛选后的原始输出。使用公开的 [LoRA PDF](https://arxiv.org/pdf/2106.09685v2)、[DoRA 源码](https://arxiv.org/src/2402.09353v6)和 [DoRA PDF](https://arxiv.org/pdf/2402.09353v6)，文件名按下方命令设置。发行包只附精简回归样例。CI 请直接使用上方未经过滤的命令，以保留退出码。

```console
$ paper-preflight blind lora.pdf | grep -F 'BLIND.PDF_AUTHOR'
FAIL BLIND.PDF_AUTHOR lora.pdf — Non-anonymous PDF author (embedded /PTEX.InfoDict object 194 0, Author)
$ paper-preflight tables dora/paper.tex | grep -F 'TABLE.AVG'
PASS TABLE.AVG paper.tex:531 — Last column mean 66.5143, printed 66.5
FAIL TABLE.AVG paper.tex:532 — Last column mean 66.9857, printed 66.9
FAIL TABLE.AVG paper.tex:533 — Last column mean 67.7, printed 67.6
$ paper-preflight figs dora.pdf | grep -F 'FIG.PDF_TYPE3_FONT'
WARN FIG.PDF_TYPE3_FONT dora.pdf — 10 visible Type 3 font objects. Check venue requirements for bitmap glyphs. In Matplotlib set pdf.fonttype=42 and ps.fonttype=42.
```

## 检查自己的稿件

```sh
paper-preflight check paper/ --strict --summary-only --format json --out counts.json
paper-preflight blind paper/ --deny-handle example-lab --allowlist public-urls.txt
paper-preflight tables paper/results.tex --higher-is-better 2 --lower-is-better Latency
paper-preflight figs paper/figures --column-width-in 6.8 --min-dpi 300
paper-preflight cite references.bib --offline-fixture snapshot.json --format md --quiet --out review.md
```

| 命令 | `--strict` 阻断条件 | `--out` 默认格式 |
|---|---|---|
| `check`、`blind`、`tables`、`figs` | 遇 FAIL 返回 1，引用中只有 invalid 和 mismatch 阻断 | 文本 |
| `cite` | 任意条目未达到 review 即返回 1，含 unverified | JSON |

`--format md` 输出检查结果表格，`--format json` 输出结构化数据。默认终端也显示结果。**`--quiet` / `-q`** 仅在终端打印一行计数，保存的文件仍可含完整明细，错误原因照常写到标准错误。**`--summary-only`** 同时脱敏终端和文件，两者可以合用。

报告请放到扫描范围外。所有子命令都支持 `--strict`、`--summary-only`、`--format json|md` 和 `--out`。默认拒绝覆写，即使指定 `--force`，输入别名、符号链接和多重硬链接仍受保护。扫描目录时，目录内新建和已有的报告路径都会被拒绝，经过符号链接进入目录也一样。请选用扫描范围外已存在的父目录。普通报告可能包含稿件内容。云端代理接触未发表稿时必须使用 **--summary-only**，终端及保存的报告只保留计数和规则码，输入错误也会脱敏。命令行参数、历史记录和代理文件权限需另行管理。

| 退出码 | 含义 |
|---|---|
| 0 | 执行完成，当前门禁未阻断。未开严格模式时发现问题也返回 0。 |
| 1 | 严格模式发现 FAIL。单独运行 cite 时沿用更严格的要求，每条都须达到 review。 |
| 2 | 参数错误、无适用文件、显式指定的单文件为空、编码或格式错误、无法写入报告。 |

扫描目录时，遇到损坏、空白或非 UTF-8 文件会记录 `INPUT.FILE` 跳过项、路径及原因，并继续处理其他文件。单独传入该坏文件仍返回 2。目录默认排除 `.sty`、`.cls`、`.bst` 模板，可显式传入单文件检查。

**WARN** 需要核对，**SKIP** 表示该项未核完。退出 0 也不能保证完全匿名或科研结论成立。

## 各模块如何判断

- **check** 按稳定顺序遍历目录，排除隐藏项、子链接和常见构建与虚拟环境目录。Markdown、TOML、README、setup.py 等项目文本进入匿名检查。TeX 另查表格，BibTeX 另查引用，PDF 同时查匿名和配图。单个 TXT、TSV 可作为引用列表。程序不会运行项目代码或编译 TeX。
- **blind** 只对 TeX、BibTeX 类文件剥离百分号注释，保留转义百分号。行内 verb 和 lstinline 代码中的引用问号不报错。检查作者、致谢、基金关键词、邮箱、本机家目录路径、未解析引用和草稿标记，放行常见匿名占位。GitHub、GitLab、Bitbucket、GitHub/GitLab Pages、Hugging Face、ORCID、Google Scholar 和 OpenReview 个人主页链接默认提醒，可按所有者路径或个人主页 ID 拒绝。检查 `\usepackage` 和 `\documentclass`，四位年份后支持单个工作坊或分轨后缀，如 `neurips_2025_ml4ps`。EMNLP、NAACL、ICLR、ACL 等常见模板的终稿、录用开关和 NeurIPS 预印本模式阻断，其他可识别会议的预印本模式提醒。允许列表每行写一条完整公共 URL。可重复用 `--deny-handle` 指定仓库所有者、用 `--deny-name` 指定姓名。拒绝规则优先，Markdown 反引号、`\verb`、`\url`、`\href` 包裹的链接同样检查。
- **tables** 按 `\midrule` 分块。列数错位阻断，精度混用提醒。方向来自 ↑、↓、对应 TeX 箭头或 Acc、F1、BLEU、ROUGE、PSNR、Loss、PPL、MSE、MAE、Error、Latency。可按表头、从 1 起算的列号或带引号的 `'*'` 覆盖。已有粗体按最优检查，下划线按次优检查，不强制标记。Avg、Average、Mean 触发均值复算，取 ± 前的中心值，容差为报告末位单位的一半。
- **figs** 用像素宽度除以目标英寸数，默认 3.3 英寸、300 DPI。1200 像素即使标记为 72 DPI，在该栏宽下也有 363.64 DPI。SVG 中的位图会提醒。PDF 只估算铺满单页时的分辨率，字体描述符缺少字体文件键会提醒。
- **cite** 整合 Research Cite Guard 2.0.2，支持 BibTeX、TSV、逐行纯文本和标准输入 `-`。BibTeX 条目外允许 `%`、`#` 注释行和常规前言。支持 Zotero、JabRef、Mendeley 的带日期导出头。疑似引用、标识符或条目间孤立键可能触发带行号的混输报错。混合格式请拆分。可用 `--input-format` 指定输入类型，用 `-j`、`-m` 同时保存两种报告。默认离线，无快照时仍检查标识符语法及尾串。仅公开数据可在 check 或 cite 中用 `--online` 启用 Crossref DOI、arXiv 编号查询。还需显式加 `--enable-title-lookup` 才会向 OpenAlex 发送缺少标识符的标题和年份，单独开启此项只影响离线回放。联网时可选参数 `--mailto` 会把联系地址发给 Crossref。未发表稿禁止联网查询。

| 引用状态 | 在 check 中 | 下一步 |
|---|---|---|
| review | PASS | 回原表核对论断、实验条件与分母 |
| invalid | FAIL | 查语法、登记源和版本，Crossref 404 不能证明文献不存在 |
| mismatch | FAIL | 核对作者、年份、题名、会议或期刊 |
| ambiguous | WARN | 人工选择候选 |
| unverified | SKIP | 补快照或稍后重试，旧称 pending |

## Limitations · 适用边界

- TeX 只检查文本模式。宏生成身份、示例代码、条件编译、跨行标记或样式定义可能造成漏报或误报。示例中的基金措辞和问号也可能命中。PDF 检查各可见对象字典中的 Author、Creator 和 Producer，以及明文或单层 FlateDecode 压缩的 XMP。XML 按命名空间 URI 识别字段，支持 CDATA 和 UTF-16。依据 [ISO 32000-1 §7.5.7](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf#page=54)，PDF 1.5+ 的 `/ObjStm` 仅支持无 `/DecodeParms` 的单层 `/FlateDecode`，只提取字典成员。要求直接整数 `/N`、`/First` 和有效索引，每流最多 10000 个对象。每份 PDF 的对象流与 XMP 共用 4 MiB 解码上限，先处理对象流，zlib 报错后停用剩余预算。加密、多级过滤器、索引损坏或预算耗尽的对象流记为 PDF_COMPRESSED 跳过项。加密、过滤器不支持、XMP 解析失败或超限时明确标记 SKIP。已知 PDF 工具网址不触发普通仓库提醒，显式拒绝规则仍生效。重复对象会提示修订层 SKIP，匿名检查扫描每个可见版本，配图检查取每个对象最后可见的版本，均不还原活动交叉引用表。PDF 扫描器识别嵌套及转义括号和十六进制串，缺少可用的直接流长度时按 endstream 与 endobj 的组合定位，无法修复任意损坏的 PDF。Creator 名称按软件列表和人名形式判断，需复核。无 OCR、页面正文提取或身份推断。
- 支持 `tabular`、`tabular*`、`tabularx` 和 `tabulary`，要求首列行名和平铺数据行。含 `\multicolumn` 或 `\multirow` 的分组表头须在 `\midrule` 前以平铺子表头结束。空子列名可从单列父标签回填，分组标题不用于推断指标方向。支持 `\cmidrule`、`\cline` 分隔线。支持 l/c/r、p/m/b、S、X、L/C/R/J 列，跳过宽度和间距参数。`*{3}{c}` 等重复列只计数，每次最多重复 100 次，嵌套最多 8 层，总列数最多 1024。支持常见样式修饰、粗体、下划线、带符号数值、星号与剑号脚注。数据行含合并单元格、自定义命令或复杂表头会跳过相关块或整表。方向不明、次优并列会跳过对应比较。独立汇总行可跨一条分隔线回算唯一的上方数据块。存在多组候选时跳过。末列 Avg.、Average 或 Mean 排除明确标为 Params 的参数量列，其余中间列都视作可比得分，请先排除其他无关数字。加权均值、隐藏精度或不同强调规则都可能造成合理差异。
- PNG 读 IHDR/pHYs，JPEG 读 SOF0/SOF2/JFIF。无法验证实际清晰度、旋转方向、完整解码或文件完整性。SVG 不访问外链。PDF 中的对象未必被使用，DPI 按直接声明的单页 MediaBox 估算。无实际放置位置、蒙版、CTM、字号、转曲、字体完整嵌入或白边判断。
- 登记服务会变化，缺失字段、多个日期、缩写和有限的刊会别名表仍需人工判断。arXiv 只用首次公开年份，不核对会场。快照受来源及采集时间限制。

## 复现与接入

运行 `python -m unittest discover -v` 和 `python benchmark/replay.py`。[样例说明](benchmark/README.md) 给出了 [DoRA 表 1](https://arxiv.org/html/2402.09353v6) 展示均值差异及 42 条引用的回放依据。仅重新制作示意图需要额外安装 Pillow。

Codex、Claude Code、Antigravity 和 Cursor 可在支持本地命令时使用[同一份技能说明](skills/paper-preflight/SKILL.md)，按客户端支持的方式安装技能目录或手动加载说明。不要把私密明细报告交给云端代理。
