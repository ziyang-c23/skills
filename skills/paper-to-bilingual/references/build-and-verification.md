# 构建管线与核验细则

本指南说明零依赖离线构建脚本 `scripts/build_bilingual.py` 与只读校验脚本 `scripts/check_bilingual.py` 的参数契约、离线渲染机制、错误/警告分级及视觉抽查流程。

## 一、离线 HTML / PDF 构建（`build_bilingual.py`）

`build_bilingual.py` 仅依赖 Python 3.11+ 标准库，不依赖 `markdown` 等第三方库、不依赖虚拟环境、也不假设当前位于 Git 仓库或已设置 `TMPDIR`。

### 1. 常用命令与参数

```sh
# 仅构建 Markdown + 离线 HTML（不依赖 Chrome，任意机器 Exit 0）
python3 -I -B "${SKILL_DIR:?}/scripts/build_bilingual.py" "${SOURCE:?}" \
  --output-dir "${OUT_DIR:?}" --formats md,html

# 同时构建 A4 打印版 PDF（需本机 Chrome/Chromium/Edge/Brave）
python3 -I -B "${SKILL_DIR:?}/scripts/build_bilingual.py" "${SOURCE:?}" \
  --output-dir "${OUT_DIR:?}" --formats md,html,pdf --layout split

# 构建真正单文件可分享 HTML（内嵌所有光栅插图与 KaTeX CSS/JS/woff2 字体，不生成 assets/）
python3 -I -B "${SKILL_DIR:?}/scripts/build_bilingual.py" "${SOURCE:?}" \
  --output-dir "${OUT_DIR:?}" --formats html --single-file
```

- `input`：可直接传 `.md` 文件路径，或传包含 `bilingual.md` 的目录。产物按 `<stem>.html` / `<stem>.pdf` 命名。
- `--output-dir DIR`：指定输出目录（默认与源文件同目录）。当输出目录不同于源目录且包含 `md` 格式时，同步写出已重写相对图片路径的自包含 `.md` 副本，**绝不修改原始输入文件**。
- `--formats md,html,pdf`：逗号分隔的目标格式子集（默认 `md,html`）。
- `--layout split|stacked`：覆盖 front matter 中的排版模式，同时作用于 HTML 与 A4 竖排打印 PDF（默认 `split` 输出 A4 双栏对照并带中线分隔，含表格的配对块在打印时自动展开为通栏并保持单语表完整，超长配对块允许跨页不断裂；需要单栏上下堆叠打印时指定 `stacked`）。
- `--source-lang en|zh`：覆盖原文语向，动态决定封面主副标题、目录顺序、双栏先后与页脚文案。
- `--shared-assets-dir DIR`：可重复指定。位于该目录内的本地图片保留相对路径引用，其余本地图片一律复制到 `<output_dir>/assets/`（重名冲突使用源路径 SHA-256 前 8 位确定性去重）。
- `--macros FILE`：显式传入 JSON 宏映射文件；未传入时零宏侵入。
- `--katex-archive FILE` / `--katex-dir DIR` / `--no-katex`：默认从随包归档 `assets/katex-0.16.22.tar.gz` 安全解包（校验成员类型、拦截 `..` 路径穿越与软链逃逸）到 `<output_dir>/assets/katex/`；开启 `--no-katex` 时跳过公式前端资源。
- `--single-file`：生成全内嵌单文件离线 HTML（零 `assets/` 目录依赖，可直接单文件发送分享）。本地及 `--shared-assets-dir` 内的光栅插图（`png`/`jpg`/`jpeg`/`gif`/`webp`/`avif`）全部编码为 `data:image/...;base64,...` 内嵌；KaTeX CSS、JS 与 `woff2` 数学字体直接从归档或 `--katex-dir` 读入内存内嵌（同等校验路径穿越与软链），不向 `<output_dir>/assets/katex/` 写盘。仅构建 `--formats html` 或 `html,pdf` 时不创建任何 `assets/` 目录；若跨目录同时输出 `md` 格式，则仍为迁移 `.md` 复制本地插图以保持 Markdown 相对链接有效，HTML 本身保持全内嵌。遇不支持内嵌的本地图片格式（如 SVG）立即报错；外部 HTTP(S) 图片链接保持外链并在构建结果 `warnings` 中提示。
- `--chrome PATH`：显式指定浏览器路径（也可通过环境变量 `CHROME` 指定）。默认保持浏览器沙箱开启且不开启 `--allow-file-access-from-files`；仅在受限容器环境明确需要时可附加 `--chrome-no-sandbox`。
- `--log-path FILE`：可选写入结构化 JSON 构建日志（不传时不产生额外日志文件；拒绝覆盖软链目标）。
- `--strict`：存在缺失本地图片时立即返回 Exit 1（路径越界、禁用协议或输出目录内软链在任何模式下均直接报错并拒绝写入）。

### 2. 安全边界、原子写入与无 Chrome 降级

- **输出目录软链防护**：建目录、解包 KaTeX、复制图片、原子替换与清理旧目录前均逐段校验 `<output_dir>` 下无软链组件，防止误删或覆写输出树外文件。
- **输入图片根边界校验**：构建器与校验器共用同一路径解析函数，统一拦截绝对路径、`..` 与百分号编码上级路径、父/叶软链越界以及禁用协议（仅允许源目录或显式 `--shared-assets-dir` 内的本地图，以及安全 HTTP(S) / 光栅 `data:image/*`）。
- **URL 协议白名单**：按 WHATWG URL 解析规则清除首尾空白与 ASCII 控制字符后再校验协议；封面 `source_url` 仅允许 `http://` 与 `https://`，正文链接仅允许 `http`/`https`/`mailto` 与相对路径，阻断含制表符/换行符的 `javascript:` 绕过。
- HTML、迁移 `.md` 与日志均在目标同目录下创建临时文件后 `os.replace()` 原子落盘，避免跨文件系统 `EXDEV` 错误与半截产物。
- PDF 导出先在自动清理的系统临时目录运行无头浏览器 `--print-to-pdf`，再暂存至输出目录同盘原子替换。
- 当环境缺少 Chrome/Chromium 时：
  - 若仅请求 `--formats md,html`，构建器正常完成并返回 Exit 0；
  - 若请求包含 `pdf`，构建器返回 Exit 1 并在标准错误明确说明未生成 PDF 及改用 `--formats md,html` 或指定 `--chrome` 的方法。

## 二、只读结构与产物校验（`check_bilingual.py`）

`check_bilingual.py` 纯只读运行（0 写入、0 建目录），禁用参数缩写（`allow_abbrev=False`）。

```sh
python3 -I -B "${SKILL_DIR:?}/scripts/check_bilingual.py" "${SOURCE:?}" \
  --output-dir "${OUT_DIR:?}" --artifacts --formats html,pdf --json --strict

# 额外核验单文件 HTML 无任何外部样式、脚本、字体或本地图片相对路径依赖
python3 -I -B "${SKILL_DIR:?}/scripts/check_bilingual.py" "${SOURCE:?}" \
  --output-dir "${OUT_DIR:?}" --artifacts --formats html --single-file --strict
```

### 1. 退出码契约

- **Exit 0**：通过（0 Error；开启 `--strict` 时亦须 0 Warning）。
- **Exit 1**：存在源码结构、配对、占位符、断图、越界软链或缺失/空产物错误（开启 `--strict` 时警告升级为 Error）。
- **Exit 2**：CLI 参数错误、非法 `--formats`、文件不存在、无法读取或非法 UTF-8。**在 `--json` 模式下，Exit 0/1/2 均输出合法 JSON**。

### 2. 错误与警告分级

| 级别 | 检查项 | 说明 |
|---|---|---|
| **Error** | 解析违规 | Front matter 未闭合或非法、`source_lang`/`layout` 非法、未闭合代码围栏、块外散落文本、空块、连续同语言块、未配对块 |
| **Error** | 占位符残留 | 块内非代码区出现 `TODO`、`TBD`、`待翻译`、`待补`、`[translation]`、`[中文]`、`Lorem ipsum`、`〈...〉` |
| **Error** | 图片、协议与越界 | 本地相对图片缺失、绝对路径、`..`/百分号编码越界、父/叶软链逃逸源目录与显式 `--shared-assets-dir`，或使用禁用图片 URL 协议 |
| **Error** | 产物缺失（`--artifacts`） | `--formats` 指定的 `.md` / `.html` / `.pdf` 缺失或文件为空 |
| **Error** | 单文件依赖残留（`--single-file`） | 配合 `--artifacts` 检查 HTML 时存在外部 `<link>` / `<script src>` / 非 `data:` CSS `url()` 或未内嵌的本地 `<img src>`（外部 HTTP(S) 图记为 Warning） |
| **Warning** | 元信息与标题 | 缺 `title_en`/`title_zh`、无标题节、空节、标题缺少中文半边、语言块内嵌套 Markdown 标题 |
| **Warning** | 中文正文过短启发式 | 自动排除代码块、公式、图片与 `References`/`参考文献` 节后，英文正文 $\ge 15$ 词且中文 CJK 字符过少 |

## 三、视觉与人工复核清单

静态脚本 `OK` 不能证明翻译准确或版面无截断。交付前按可用工具执行复核：

1. **离线 HTML 检查**：在浏览器中离线打开 `<stem>.html`，核对封面信息、目录跳转、所选双栏或堆叠布局（由构建参数 `--layout` 或 front matter 指定）、长公式渲染（KaTeX 无红字报错）、宽表横向滚动、以及同图通栏双语图注。
2. **PDF 抽查（已生成 PDF 且本机有 Poppler 时）**：
   ```sh
   pdfinfo "${OUT_DIR:?}/${STEM:?}.pdf"
   pdftoppm -f 1 -l 1 -r 96 -png "${OUT_DIR:?}/${STEM:?}.pdf" "${PREVIEW_DIR:?}/first"
   pdftoppm -f "${LAST_PAGE:?}" -l "${LAST_PAGE:?}" -r 96 -png "${OUT_DIR:?}/${STEM:?}.pdf" "${PREVIEW_DIR:?}/last"
   ```
   抽查首尾页、最长公式页、宽表页与含图页，确认无中文缺字（方块乱码）、无表格裁切、无公式溢出。
3. **全文覆盖复核**：对照阶段一登记的源清单，确认各章节、附录、图表与引文无整段漏译或新增编造内容；未执行的检查项在交付报告中如实标明。
