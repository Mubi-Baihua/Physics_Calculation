# Physics Calculation（物理计算器）

一个物理计算器：**桌面端用 PySide6**，**手机端（Android）用 Flet**（Flutter / Material 3）重写了同一套界面，两端共用计算核心与数据。一行输入写清已知量，程序自动挑选「只差一个未知量」的公式，一步一步推出其他物理量；同时支持单位换算、一元方程、方程组与不等式的精确求解。单位和公式全部存放在 JSON 里，随时可以自定义。

![主界面](shots/main_electric.png)

## 界面

单窗口 + 可停靠面板，每个面板都能拖动、浮动、叠成标签页，关闭后可从「视图」菜单重新打开，排布会自动记住。

默认排布：上方从左到右是「历史记录 / 计算 / 常量与变量 / 公式表（单位表叠成标签）」，**输入条横跨整个底部**；「视图 → 重置布局」可随时回到这套排布。菜单栏是「视图 / 帮助 / 更多功能 / 设置」——没有「文件」菜单，帮助里只有语法说明，数据管理都收在「设置」里。桌面端设置是**独立窗口**（非模态，可与主窗口同时操作），提供外部 JSON 导入；桌面表格列超出可视宽度时可用表格底部的横向滚动条查看，不会撑宽页面。反馈邮箱、项目网址、Github 与署名先留空，填上 `src/physics_calc/__init__.py` 里的常量即会出现。

Android 手机端是独立的 **Flet** 界面（`src/physics_calc/mobile/`），Material 3 风格、跟随系统深浅色，状态栏/导航栏透明且图标自动反色，内容用 `SafeArea` 避开刘海与手势区，**没有上下黑边**。固定布局：上方是「历史 / 常量变量 / 公式 / 单位」四页标签区，中间是计算结果，底部是输入框加一排快捷键（`+ − × ÷ = ( ) √`，点一下像正常输入一样插到光标处，有选中文字则替换；没点过输入框、拿不到光标时自动插到末尾）和「计算 / 语法 / 更多功能 / 设置」四个等宽按钮，没有任何可拖动的东西。输入框右对齐、提示语为「请输入算式」并带一键清空按钮；数值输入框默认调起系统数字键盘，公式/字母/单位符号输入框切到系统输入法的英文键盘，全程不触发安全键盘。软键盘弹出（底部 insets 变大）或横屏变矮时，标签区自动隐藏让位，输入区（含快捷键）始终完整可见。返回键遵循 Android 习惯逐级返回（编辑页 → 设置 → 主界面 → 切到后台）：先关弹窗/底部面板，再收键盘，再回上一层，不直接退出应用。手机端的设置、JSON 编辑器与语法说明都是**铺满整屏的独立页面**，不弹对话框、也不占标签栏；JSON 编辑页可修改 formulas.json、units.json、variables.json、elements.json，保存前校验数据并写回；手机端不显示导入按钮，也没有「打开目录」。「更多功能」也是独立整屏页，目前提供化学方程式计算（方程式配平、相对分子质量与质量计算，固定两行化合物、化学式可下拉选择；质量计算结果支持右键/长按复制数值、结果或计算过程），手机端与桌面端顶栏一样「更多功能」位于「设置」左侧。

| 面板 | 作用 |
| --- | --- |
| 输入 | 写一行算式，回车计算；只写数值和单位时，用单选框确认它属于哪个物理量 |
| 计算 | 结果表：量、数值、分数、单位、依据（字母算式，如 `I = U / R`）；同一量有多种算法时**表格上方**给出单选按钮，选择后重新计算 |
| 历史记录 | 每条记录一张卡片：上行是算式、下行是结果摘要、右上角是时间。**单击**把这条当时算出的完整结果同步显示到「计算」面板（不重算，看到的就是当初那次）；**双击**回填输入框并重新计算；右键/长按可复制算式、复制结果、删除单条 |
| 公式表 | 按分类浏览全部公式；单击只选中，**点「复制」按钮（或右键菜单的复制项）才复制**等式，按钮行会显示刚复制的内容；点击不会改动输入框，需要填进去请点「插入」，公式会像正常输入一样插在输入框光标处（有选中文字则替换） |
| 单位表 | 同一量纲内换算；单击只选中，**点「复制」按钮（或右键菜单的复制项）才复制**该格内容（单位符号、数值、换算关系）；需要插入单位请点「插入」，单位同样插在光标处 |
| 常量与变量 | 常量（如重力系数 g）双击数值即可修改；字母变量名限一个英文字母，如 `x = 1 A`，输入中引用该字母时参与计算；名称不合规时可改名或取消 |

## 输入语法

| 写法 | 含义 |
| --- | --- |
| `U=6V,R=4Ω` | 逗号分隔多个已知量，自动推出 `I = 1.5 A`、`P = 9 W` |
| `x+y=3;x-y=1` | 分号联立求解 |
| `2x+3=7`、`1/R=1/4+1/6` | 方程，未知量在分母也能解 |
| `U=6V,R=4Ω,=I` | 等号后只写符号：指定要求解的量 |
| `2x+3>7`、`x^2-5x+6<=0` | 不等式，运算符与 Python 一致，给出解集 |
| `6V > mV` | 大于号右侧是单位时做单位换算 |
| `1+1`、`2^10`、`(2+3)*4` | 普通算式，直接给出结果，不带单位 |
| `√8`、`√(3+4)`、`sqrt(8)` | 平方根；`√` 与 `sqrt()` 等价 |
| `9√3`、`8√3`、`16√4` | **n 次根**：根号后紧跟的数字是根指数，分别是 9 的立方根（³√9）、∛8=2、16 的四次方根 |
| `3(√9)` | 根号前用括号隔开表示倍数，等于 3 倍根号 9 = 9 |
| `sin30`、`sin(30°)`、`cos60`、`tan45` | 三角函数，默认按「度」算；写 `sin(0.5rad)` 则按弧度 |
| 精确形式 | 化简前/计算前的根式写法统一显示在「分数」列：`√8` → `2√2`、`sin45` → `√2/2`、`9√3` → `³√9` |
| `m=2kg` | 重力系数 g 默认取 `10 N/kg`，直接推出 `G = 20 N` |
| `x=1A,b=2A,x+b` | 字母变量：`x` 与 `b` 定值后直接相加，得 `3 A` |
| `2J`、`2m` | 只写数值和单位，程序按同一行的已知量判断它属于哪个物理量 |

**常量**：重力系数 g 默认 `10 N/kg`，在「常量与变量」面板里双击数值即可修改（写入 `variables.json` 的 `value` 字段）；也可以在输入里写 `g=9.8N/kg` 只对这一次生效。

**变量**：在面板里填写「字母 / 数值 / 单位」添加，或直接写 `x=1A`；引用时值自动代入，`x+b` 得 `3 A`，`x*2` 沿用单位。`Ctrl+Shift+字母` 也能把选中的结果存成一个变量（字母变量一律小写）。变量和计算历史一样会自动保存到用户目录的 `assignments.json`，重启后继续可用；删除或清空变量也会同步写回。

**只写数值和单位时如何定位**：程序先按同一行已有的已知量收窄范围。例如 `2m,n=3` 只把 `2m` 认作绳端移动距离或物体上升高度（`h`、`s绳`），不会列出路程、力臂这些不相干的量；只剩一个可能时直接采用，不再询问。

当同一个量存在多条可用算式时（例如串联 `R = R1 + R2` 与并联 `R = R1·R2/(R1 + R2)`），计算面板**结果表上方**会列出这些算式，默认采用第一条，选中另一条即按新算式重新计算。选项的排列顺序固定按公式库顺序，切换选择时只改变勾选状态，不会因为「当前采用」而把某一项挪到最上面。

电学分类内置串并联电路的电压、电流公式：`U = U1 + U2`（串联电压）、`U = U1 = U2`（并联电压）、`I = I1 = I2`（串联电流）、`I = I1 + I2`（并联电流）。启动时会检查公式列表（以及用到的 U1、U2、I1、I2 物理量），旧数据里缺少就自动补进用户数据，已存在则不改动。

其他约定：

- **精确运算**：内部用 `Fraction`，`1/3`、`5/18` 这类结果没有浮点误差，分数列与数值列同时显示。
- **单位宽松**：`ma`、`MA`、`mA` 都识别为 `mA`；`m3` → `m³`、`kW.h` → `kW·h`。
- **全角半角不区分**：`Ｕ＝６Ｖ，Ｒ＝４Ω` 与半角写法等价。
- **空格只作视觉分隔**，不影响解析；`²`、`³` 可直接写。
- 界面上按回车才报语法错误，输入过程中不打扰。

## 快捷键

| 按键 | 作用 |
| --- | --- |
| `Enter` | 计算 |
| `↑` / `↓` | 回溯历史输入 |
| `Ctrl+Shift+字母` | 把选中的结果赋给该字母（统一小写，`Ctrl+Alt+字母` 同样有效） |
| `F1` | 语法说明 |
| `F5` | 重新加载数据文件 |
| `Ctrl+Q` | 退出 |

## 安装与运行

需要 Python 3.10+。

```bash
pip install -e ".[desktop]"
physics-Calculation
```

`pip install -e ".[desktop]"` 以 src 布局（`src/physics_calc`）可编辑安装 PySide6 桌面端，并注册 `physics-Calculation` 命令。也可以：

```bash
python run.py
# 或
python -m physics_calc
```

手机界面是 Flet 实现的，可在电脑上以手机窗口预览（与真机运行同一份 `physics_calc.mobile.app`）：

```bash
pip install -e ".[mobile]"   # 安装 flet；首次运行会自动下载 flet-desktop 客户端
python run_mobile.py
```

Windows 上也可以直接双击 `run_mobile.bat`（内部调用 `run_mobile.py`）。Android 安装包里由 `src/mobile_main.py` 作为 Flet 入口启动同一套界面。桌面端与手机端都会自动跟随系统深浅色，系统切换时界面即时换色；Android 状态栏图标也会自动反色。调试时可用 `PHYSICS_CALC_THEME=dark` 或 `PHYSICS_CALC_THEME=light` 强制指定桌面端主题。

## 图标

`LOGO/Physics_Calculation.png`（1024×1024，带透明通道）是母版，各处图标都从它派生：

| 出现位置 | 实际使用的文件 |
| --- | --- |
| 窗口标题栏、任务栏、任务切换器 | `src/physics_calc/data/app.ico`（16/24/32/48/64/128/256 七档） |
| exe 文件图标、桌面与开始菜单快捷方式 | Nuitka `--windows-icon-from-ico=packaging/app.ico` |
| 安装程序自身、控制面板里的卸载项 | Inno Setup `SetupIconFile` → `packaging/app.ico` |
| Android 桌面图标（Flet） | `src/assets/icon.png`（Flet 的 `assets/icon.png`，由它生成各密度图标与启动图） |

换 logo 后重新生成这些文件即可：

```bash
python tools/make_icon.py LOGO/Physics_Calculation.png packaging/app.ico
cp LOGO/Physics_Calculation.png src/physics_calc/data/logo.png
cp LOGO/Physics_Calculation.png src/assets/icon.png
cp packaging/app.ico src/physics_calc/data/app.ico
```

`tools/make_icon.py` 会把母版降采样成七档，按 ICO 容器格式拼进一个文件——只用 256px 单张时，任务栏那 16px 会明显发虚。

## 数据文件

首次运行自动生成：

- Windows：`%APPDATA%\PhysicsCalculation\`
- macOS / Linux：`~/.config/PhysicsCalculation/`
- Android（Flet）：应用专属目录 `FLET_APP_STORAGE_DATA/PhysicsCalculation/`
- 也可用环境变量 `PHYSICS_CALC_DATA` 指定目录

```
units.json      量纲 + 单位（含换算系数）
variables.json  物理量（符号、名称、量纲）
formulas.json   公式（名称、分类、等式、说明）
elements.json   元素周期表（符号、名称、原子序数、相对原子质量）
history.json    计算历史（最近 200 条，含结果快照）
assignments.json  字母变量（常量与变量面板里的自定义赋值）
```

内置 JSON 通过 `pkgutil` 从包内读取（不依赖 `__file__` 是真实路径），因此在 Android 上由 Flet 打进 APK 内的 zip 也能正常加载；写入用户目录后再由 `storage` 统一管理。桌面端和手机端共用同一份 `history.json`（字段完全一致，分数存成字符串）和 `assignments.json`（字母变量，数值同样按最简分数保存），电脑预览与手机真机之间可以互通历史记录和变量；这两份运行时数据不参与内置数据的覆盖 / 导入。

扩展/自定义方式：

- 公式、单位、变量、元素四份 JSON 可在界面里直接增删，或通过手机端「设置 → 编辑 xxx.json」修改；保存前都会用 `Library.from_dicts` / `parse_elements` 完整校验，校验失败不会覆盖原文件。
- 桌面端设置页的「文件」区可分别导入这四份 JSON；选中文件后先与另外三份现有数据组合做完整校验，确认无误再覆盖用户目录里的对应文件并立即重载界面。手机端不提供导入按钮，统一用应用内 JSON 编辑页或「恢复默认数据」。

### 数据格式

`units.json`

```json
{
  "dimensions": [
    { "key": "length", "name": "长度", "default": "m", "units": ["m", "dm", "cm"] }
  ],
  "units": [
    { "symbol": "m",  "dimension": "length", "factor": "1" },
    { "symbol": "cm", "dimension": "length", "factor": "1/100" },
    { "symbol": "℃", "dimension": "temperature", "factor": "1", "offset": "0" },
    { "symbol": "K",  "dimension": "temperature", "factor": "1", "offset": "-273.15" }
  ]
}
```

`factor` 是「1 个该单位 = 多少个基准单位」，可以写分数，保证换算精确。`offset` 是零点偏移，只用于温度这类有绝对零点的量纲：`基准值 = (数值 + offset) × factor`，例如温度以 `℃` 为基准，`333.15 K` 换算后就是 `60 ℃`。

`variables.json`

```json
{ "variables": [{ "symbol": "v", "name": "速度", "dimension": "velocity" }] }
```

可选的 `value` 是该物理量的默认数值（国际单位），求解时会自动当作已知量，例如 `{ "symbol": "g", "name": "重力系数", "dimension": "g_field", "value": "10" }`。

`formulas.json`

```json
{
  "categories": ["运动"],
  "formulas": [
    { "name": "速度公式", "category": "运动", "equation": "v = s / t", "note": "单位要统一" }
  ]
}
```

`equation` 用普通算式书写：`*` 或 `·` 乘，`/` 除，`^` 乘方，`( )` 括号，`2x` 这种隐式乘法也支持；未知量用字母（支持 `ρ`、`η`、`Δt`、`F浮`、`V排` 等中文/希腊字母），程序对任意一个符号都能求解。

`elements.json`

```json
{
  "version": 1,
  "elements": [
    { "symbol": "H", "name": "氢", "atomic_number": 1, "mass": "1" },
    { "symbol": "Cl", "name": "氯", "atomic_number": 17, "mass": "35.5" }
  ]
}
```

`mass` 是相对原子质量，可写小数或分数；化学方程式计算里的相对分子质量、配平与质量计算都实时读取这份表，修改后立即生效（`symbol` 须符合元素符号格式，同一元素不能重复，`atomic_number` 与 `mass` 必须大于 0）。

## 项目结构

```
Physics_Calculation/
├── pyproject.toml              依赖分组：desktop（PySide6）/ mobile（flet）+ Flet 打包配置
├── run.py                      桌面端启动（PySide6）
├── run_mobile.py / .bat        手机界面桌面预览（Flet）
├── src/
│   ├── mobile_main.py          Android 打包入口（flet build 自动启动）
│   ├── assets/icon.png         Android 图标源图（1024×1024）
│   └── physics_calc/
│       ├── app.py              桌面端入口（字体、样式、数据加载）
│       ├── __main__.py         python -m physics_calc
│       ├── core/
│       │   ├── numbers.py      Fraction 解析/格式化（分数、×10ⁿ）
│       │   ├── expr.py         表达式解析、有理函数化简、一元方程求解
│       │   ├── library.py      量纲/单位/物理量/公式注册表（JSON 驱动）
│       │   ├── chemistry.py    元素表校验、化学式解析、方程式配平与质量计算
│       │   ├── solver.py       单公式求解 + 已知量正向推理
│       │   ├── command.py      输入行解析与执行（逗号/分号/不等式/换算）
│       │   ├── inequality.py   不等式分段求解与解集文字
│       │   └── storage.py      用户数据目录与 JSON 读写（pkgutil 读取内置数据，兼容 zip 打包）
│       ├── data/               内置默认数据（打包时一并安装）
│       ├── mobile/             Flet 手机端
│       │   ├── controller.py   计算/变量/常量/公式/单位/JSON 校验（纯 Python，无 GUI 依赖）
│       │   ├── history.py      history.json 序列化（与桌面端格式一致）
│       │   └── app.py          Material 3 手机界面、路由、返回键与键盘/安全区适配
│       └── ui/                 桌面端 PySide6 界面
│           ├── main_window.py  主窗口、停靠面板、菜单与布局记忆
│           ├── panels.py       六个面板
│           ├── mathrender.py   分数线的绘制委托
│           └── theme.py        配色与 QSS
├── tests/                      核心/手机端业务/桌面 UI 测试
├── packaging/                  仅剩 Windows 图标 app.ico 与固定 debug keystore
├── tools/                      截图与尺寸探测脚本
└── shots/                      界面截图
```

## 测试

```bash
python -m tests.test_core
python -m tests.test_mobile
```

`test_mobile` 覆盖手机端业务层：计算与历史记录（含与桌面端一致的 JSON 字段、分数存成字符串）、歧义量选择、多算式切换、变量与常量、公式/单位表增删、JSON 编辑校验。桌面端 `test_ui` 需要 PySide6：

```bash
python -m tests.test_ui
```

生成界面截图（不弹窗）：

```bash
python tools/screenshot.py
```

## 打包

Windows 安装包与 Android APK 都由 GitHub Actions 生成，不需要在本地装 Nuitka / Inno Setup / Flutter / Android SDK。

在仓库的 **Actions → 打包 Physics Calculation → Run workflow** 里选目标：

| target | 产物 |
| --- | --- |
| `windows` | `PhysicsCalculation-Windows-Setup-<channel>` 里的 `Physics Calculation [Preview ]<版本> setup.exe` |
| `android` | `PhysicsCalculation-Android-APK-<channel>` 里的 `PhysicsCalculation-[Preview-]<版本>-arm64-v8a.apk` |
| `both` | 两个作业并行跑，互不影响：一个失败不会连累另一个 |

流程只上传 Artifact，**不发 Release、不写回分支**。版本号取自 `src/physics_calc/__init__.py` 的 `__version__`，改完再点 Run workflow 即可。打包工作流还有两个版本输入：`pyside_version`（Windows 用，默认 `6.12.1`）和 `flet_version`（Android 用，默认 `1.1.4`），以及 `channel`（`release` 正式版 / `preview` 预览版）；Artifact 名末尾会带 `-release` / `-preview` 后缀，避免正式版与 Preview 同步发布时同名产物互相覆盖。

## 在线更新与 Release

程序内置在线更新（电脑端与手机端共用 `physics_calc.core.updater`）：

- 启动时若勾选了「自动更新」，或手动点击 **设置 → 检查更新**，会请求 GitHub 最新 Release 并与当前版本比较；
- 发现新版本后弹窗展示更新说明（来自 Release 正文，即下方工作流生成的提交记录），询问是否下载；
- 点「下载更新」前会先检查下载目录里是否已有**同名且完整**的安装包（桌面为系统下载目录，手机端为更新缓存目录）：有就直接进入安装确认，不再重复下载；同名但大小不符（未下完 / 损坏）时照常重新下载；
- 下载在后台进行，**进度条只显示在设置页**（细线进度条 + 百分比 + 「取消下载」按钮；手机端取消按钮在进度条右端），只在下载过程中显示，空闲 / 完成 / 取消后自动隐藏，期间可以继续计算；
- 下载完成后弹窗询问是否现在安装，确认后自动启动安装程序（Windows 安装包 / Android 系统安装界面）；
- 下载同时尝试 GitHub 官方与多个镜像源，并按 Range 分片 16 线程并发下载，失败自动切换源；空闲线程会从慢线程尚未下完的分片尾部切走一半继续下载（动态重新分配），避免前面快、收尾慢；
- 每次启动会检查系统下载目录（手机端为更新缓存目录），发现当前版本或更早版本的本程序安装包（含未下完的 `.part` 残留）就立即删除；只清理当前渠道（正式版 / Preview 分开），不高于当前版本的才删，比当前版本新的安装包保留。

发布由 Actions 手动触发，先由工作流构建，再发布 GitHub Release：

- **正式版**：`.github/workflows/release.yml`（Actions → Release → Run workflow）；手动触发时有布尔选项「同步发布 Preview 版本」（`sync_preview`，true / false，**默认 true**）：选 true 时在正式版生成版本号与标签后，同步并行调用 `preview-release.yml` 发布一份基于同一提交的 Preview 预发布；选 false 则只发布正式版；
- **Preview 版**：`.github/workflows/preview-release.yml`（Actions → Preview Release → Run workflow；也可被 `release.yml` 以可复用工作流方式调用，并用 `ref` 指定检出引用）。
- **定时自动 Preview**：`.github/workflows/preview-auto.yml`（每天北京时间 04:00 自动运行，也可手动 Run workflow）——检测 `develop` 分支自上次运行以来有没有新提交：有新提交就调用 `preview-release.yml` 以该提交打出一个新的 Preview 预发布；没有新提交则本次不打包、不发布，并在下一次运行时把这个「空跑」的运行记录删掉（逻辑同 F_HamLog 的 `preview.yml`）。

两者流程一致：

1. 正式版运行 `tools/next_version.py --apply` 生成新版本号并写回 `src/physics_calc/__init__.py`：形如 `1.0.2651.1`，前两段取自源码里的 `主.次`，第三段 `2651` 是两位年份 `26` + 两位 ISO 周数 `51`，第四段 `1` 是本周第几个版本（根据已有 `v*` 标签自动递增）；
2. Preview 版运行 `tools/next_version.py --preview` 按精确年月日时分（北京时间）生成版本号，形如 `Preview 1.0.2612201418`（前两段同样取自当前 `主.次`，`2612201418` 为 `YYMMDDHHmm`）；**Preview 版本号不写回代码分支**，只通过 `build.yml` 的临时版本输入注入到本次构建的工作区，对应标签为 `Preview-v1.0.2612201418`；
3. 发布说明按渠道各自计算：正式版取「上一次正式版标签 `v*` 到本次提交」，Preview 取「上一次 Preview 标签 `Preview-v*` 到本次提交」，包含提交标题、提交人与日期（自动生成的 `chore(release)` 版本号提交不计入）；
4. 正式版提交版本号（带 `[skip ci]`）并打 `v<版本>` 标签；Preview 版不提交、不推送分支，只在发布时把 `Preview-v<版本>` 标签指向当前提交；两者都复用 `build.yml` 对应 `channel` 打出 Windows 安装包与 Android APK，一起作为 Release 资产上传；
5. 正式版以普通 Release 发布并标记 Latest；Preview 版以 GitHub 预发布（`--prerelease`，不占 Latest）发布。

**Preview 与正式版共存**：Preview 渠道使用独立标识与独立签名密钥——应用显示/安装名称只改为 `Physics Calculation Preview`（图标、可执行文件名、运行窗口标题都不变），Windows 使用不同的 AppId / 安装目录；Android 使用独立 applicationId `org.physicsCalculation.physicsCalculation.preview` 和独立固定 keystore `packaging/debug_keystore_preview.b64`（同样 storepass / keypass 为 `android`、别名 `androiddebugkey`，证书 SHA-256 `1A:64:E2:11:67:B0:72:86:11:9C:C3:D9:5C:5F:0E:61:D3:60:33:9F:EA:51:FE:99:C2:39:E2:92:1F:68:DD:4B`），可在同一台设备上与正式版同时安装。

**更新通道**：`physics_calc.core.updater` 会读取当前 `__version__`——带 `Preview` 时只检查标签含 `Preview` 的 Release；正式版自动忽略所有带 Preview 标签以及 GitHub 预发布的 Release，不会下载 Preview 包。手机端与电脑端共用这套逻辑。

- Windows：Nuitka 打出 `main.dist`，再由 Inno Setup 编译成安装包（脚本在 `.github/inno/PhysicsCalculation.iss`）。打包时用 `--nofollow-import-to=physics_calc.mobile` 排除手机端模块，安装包不需要 Flet。
- Android：**Flet** 的 `flet build apk`（Flutter + serious_python）。Flet CLI 会自动安装与之匹配的 Flutter SDK 并缓存到 `~/flutter`，APK 内由 serious_python 自带 Python 3.14 运行时；应用入口为 `src/mobile_main.py`，图标取自 `src/assets/icon.png`。产物是 `arm64-v8a` 单架构包，applicationId 与原包一致（`org.physicsCalculation.physicsCalculation`），可直接覆盖安装旧版。
- **固定签名**：工作流在编译前用仓库自带的 `packaging/debug_keystore.b64` 还原到 `~/.android/debug.keystore`（storepass / keypass 均为 `android`，别名 `androiddebugkey`），再通过 `flet build apk --android-signing-key-store ... --android-signing-key-store-password android --android-signing-key-password android --android-signing-key-alias androiddebugkey` 显式写入 release 签名配置，**不依赖 AGP 默认 debug 签名位置，也不需要配置任何 GitHub Secret**；编译后再用 `apksigner` 校验产物证书与固定 key 一致：SHA-256 `0D:18:3F:F2:57:D5:E0:D1:37:0B:5D:B6:FA:AE:07:A6:38:C5:A6:02:F7:51:09:1F:C8:8F:F4:0A:FF:18:68:7E`（SHA1 `D9:05:B3:89:E7:E3:1B:37:03:4F:C8:F5:DC:18:88:D8:FB:FE:9B:8D`）。只在手机上还装着更早的「随机签名」旧包时需要先卸载一次：`adb uninstall org.physicsCalculation.physicsCalculation`。

本地手工打 Windows 包（可选）：

```bash
pip install nuitka PySide6==6.9.3
python -m nuitka --standalone --enable-plugin=pyside6 --windows-console-mode=disable ^
  --main=src/physics_calc/__main__.py --output-filename="Physics Calculation" ^
  --output-folder-name=main --include-package=physics_calc --include-package-data=physics_calc ^
  --nofollow-import-to=physics_calc.mobile
ISCC.exe /DMyAppVersion=1.0.0 /DOutputBaseFilename="Physics Calculation 1.0.0 setup" ^
  /DMyAppExeName="Physics Calculation.exe" /DRepoRoot="%CD%" .github\inno\PhysicsCalculation.iss
```

本地手工打 Android APK（可选，需要 Flutter 依赖的 JDK 17 / Android SDK，Flet CLI 会补齐其余工具）：

```bash
pip install "flet-cli==1.1.4"
# Windows 下 keystore 路径为 %USERPROFILE%\.android\debug.keystore
base64 -d packaging/debug_keystore.b64 > ~/.android/debug.keystore && chmod 600 ~/.android/debug.keystore
flet build apk --project PhysicsCalculation --artifact PhysicsCalculation \
  --product "Physics Calculation" --bundle-id org.physicsCalculation.physicsCalculation \
  --build-version 1.0.0 --build-number 1 --arch arm64-v8a --python-version 3.14 \
  --android-signing-key-store ~/.android/debug.keystore \
  --android-signing-key-store-password android --android-signing-key-password android \
  --android-signing-key-alias androiddebugkey \
  --yes -o release_android
```

`[tool.flet.app]` 在 `pyproject.toml` 里指定 `path = "src"`、`module = "mobile_main"`，`[tool.flet.android] dependencies` 只声明 `flet`，所以 `project.dependencies` 留空不会把 PySide6 打进 APK。Flet 在安卓上把纯 Python 打成 zip 通过 zipimport 加载，`storage.bundled_bytes()` 使用 `pkgutil.get_data` 读取内置 JSON，不依赖 `__file__` 是真实路径；用户数据写入 `FLET_APP_STORAGE_DATA/PhysicsCalculation/`。
