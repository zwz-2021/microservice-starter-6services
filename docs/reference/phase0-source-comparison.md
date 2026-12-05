# Phase 0 任务书版本核对记录

核对日期：2026-10-11。只读取原始文件，不改写两版 DOCX 和已有抽取副本。

| 文件 | SHA256 |
|---|---|
| 微服务异常检测系统(1).docx | F6B81841035710541BFE00B43411FCBEB5B1FC9AAABFDCFC3914733694C436A7 |
| 微服务异常检测系统(2).docx | E1D4C7EACE76442DBEC7495A7FA47DA8A375E995CBC59AF1935CD0376FCAF633 |

方法：PowerShell `System.IO.Compression.ZipFile.OpenRead` 读取 `word/document.xml`；以 OOXML `w` 命名空间选取 `//w:body//w:p`，顺序拼接每段 `.//w:t`，忽略空段落，按 P001 起编号。两版均 19 段。该方法涵盖正文段落（包括正文表格内段落），不用于确认视觉排版、页数、页眉页脚或元数据是否变化。

| 段落 | 定位 | 对比结果 |
|---|---|---|
| P001–P013 | 标题、简介、涉及技术、架构、采集/检测/关联/展示/流程 | 文本逐段相同 |
| P014 | §4(5) 系统部署 | 旧：“推荐使用 Docker Compose 启动三个模拟微服务、Prometheus 和检测程序”；新：“推荐使用 Docker Compose 启动6-10个模拟微服务、Prometheus 和检测程序”。其余该段文本相同 |
| P015 | 分工建议标题 | 相同，保留“实际上单人完成” |
| P016 | 分工建议正文 | 旧：“一人负责模拟微服务和日志采集”；新：“一人负微服务和日志采集”。如实记录，不推断是否笔误或额外功能变化；其余该段相同 |
| P017–P019 | 评价标题、评价指标、预期结果 | 逐段相同 |

最新原文没有六个业务服务名称、真实电商数据库所有权或六服务交易状态机；这些来自用户明确约束及本项目设计。§3 的 ELK/EFK 与 PyTorch/TensorFlow 两版均保留，功能章节仍指定 Rules/Statistics/Isolation Forest；是否必须实现额外技术交由 Phase 0 审核，见 DECISIONS ADR-003。

可重复的只读比较命令（仓库根目录 PowerShell）：

```powershell
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Read-SourceParagraphs([string]$sourcePath) {
    $archive = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $sourcePath))
    try {
        $reader = [System.IO.StreamReader]::new($archive.GetEntry('word/document.xml').Open())
        try { [xml]$xmlDoc = $reader.ReadToEnd() } finally { $reader.Dispose() }
        $ns = [System.Xml.XmlNamespaceManager]::new($xmlDoc.NameTable)
        $ns.AddNamespace('w', 'http://schemas.openxmlformats.org/wordprocessingml/2006/main')
        foreach ($paragraph in $xmlDoc.SelectNodes('//w:body//w:p', $ns)) {
            $paragraphText = ($paragraph.SelectNodes('.//w:t', $ns) | ForEach-Object { $_.'#text' }) -join ''
            if ($paragraphText.Trim()) { $paragraphText }
        }
    } finally { $archive.Dispose() }
}
$oldParagraphs = @(Read-SourceParagraphs 'docs/reference/微服务异常检测系统(1).docx')
$newParagraphs = @(Read-SourceParagraphs 'docs/reference/微服务异常检测系统(2).docx')
if ($oldParagraphs.Count -ne 19 -or $newParagraphs.Count -ne 19) { throw '源文档段落数变化，请重新核对' }
0..18 | Where-Object { $oldParagraphs[$_] -cne $newParagraphs[$_] } | ForEach-Object {
    [pscustomobject]@{ Paragraph = $_ + 1; Old = $oldParagraphs[$_]; New = $newParagraphs[$_] }
} | Format-List
Get-FileHash -Algorithm SHA256 -LiteralPath 'docs/reference/微服务异常检测系统(1).docx','docs/reference/微服务异常检测系统(2).docx' | Format-List Path,Hash
```
