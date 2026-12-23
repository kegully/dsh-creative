# 项目内置中文字体

本项目的中文海报文字排版只使用下列随项目分发的字体，不依赖 Windows 系统字体。两款字体均采用
**SIL Open Font License 1.1（OFL-1.1）**，允许自由使用、研究、修改和再分发；字体文件本身不得单独出售。
随附的 `OFL-*.txt` 是各自的许可文本，分发本项目时请一并保留。

| 文件 | 字体 | 版权/来源 | 许可 |
| --- | --- | --- | --- |
| `NotoSansSC-Variable.ttf` | Noto Sans SC（思源黑体），可变字重 100–900 | [Google Fonts: Noto Sans SC](https://github.com/google/fonts/tree/main/ofl/notosanssc) | SIL OFL 1.1，见 `OFL-NotoSansSC.txt` |
| `ZCOOLXiaoWei-Regular.ttf` | ZCOOL XiaoWei（站酷小薇体） | [Google Fonts: ZCOOL XiaoWei](https://github.com/google/fonts/tree/main/ofl/zcoolxiaowei) | SIL OFL 1.1，见 `OFL-ZCOOLXiaoWei.txt` |

用途：

- 国风典雅：标题、宣传语使用站酷小薇体；产品名称和产品信息辅助文字使用思源黑体。
- 年轻潮流：标题、宣传语和辅助文字使用思源黑体（ExtraBold / Black / Medium 等字重）。
- 极简高级：标题、宣传语和辅助文字使用思源黑体（Light / Regular / Medium 等字重）。

字体文件 SHA-256：

- `NotoSansSC-Variable.ttf`：`a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da`
- `ZCOOLXiaoWei-Regular.ttf`：`a42b620140f493db42f741351dfbf343c0936d58588ee8004b8b2a218d997ff1`

项目渲染代码为 `poster_typography.py`；文字排版在服务端通过 Pillow / FreeType 进行，浏览器不加载字体文件。
