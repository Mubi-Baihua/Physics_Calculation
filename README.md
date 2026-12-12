# Physics Calculation（物理计算器）

一个用 **PySide6** 写的物理计算器：一行输入写清已知量，程序自动挑选「只差一个未知量」的公式，一步一步推出其他物理量；同时支持单位换算、一元方程、方程组与不等式的精确求解。单位和公式全部存放在 JSON 里，随时可以自定义。

![主界面](shots/main_electric.png)

## 界面

单窗口 + 可停靠面板，每个面板都能拖动、浮动、叠成标签页，关闭后可从「视图」菜单重新打开，排布会自动记住。

默认排布：上方从左到右是「历史记录 / 计算 / 常量与变量 / 公式表（单位表叠成标签）」，**输入条横跨整个底部**；「视图 → 重置布局」可随时回到这套排布。菜单栏是「视图 / 帮助 / 设置」——没有「文件」菜单，帮助里只有语法说明，三份 JSON 导入、版本与数据目录都收在「设置」里。设置页按「信息行 / 分隔线 / 版本行（自动更新、检查更新）/ 分隔线 / 数据目录 / 分隔线 / 文件 / 署名」的版式排布；桌面端是**独立窗口**（非模态，可与主窗口同时操作），Android 端是**铺满整屏的独立一页**，不弹对话框、也不占标签栏。两端设置页内容一致，只是手机端没有「打开目录」（进不了系统文件管理器）；「文件」区放 `导入 formulas.json…` / `导入 units.json…` / `导入 variables.json…` 三项，手机端使用系统文件选择器，取消时直接返回且不触发导入。反馈邮箱、项目网址、Github 与署名先留空，填上 `src/physics_calc/__init__.py` 里的常量即会出现。

Android 上是另一套固定布局：上方是「历史 / 常量变量 / 公式 / 单位」四页标签区（标签栏在页面下方），中间是计算结果，底部是输入框加一排快捷键（`+ − × ÷ = ( ) √`，点一下插到光标处）和「计算 / 语法 / 设置」三个等宽按钮，没有任何可拖动的东西。返回键不会退出应用：先关弹窗、再收键盘、再回主界面/第一个标签页，最后才切到后台。软键盘弹出时标签区自动让位，输入区（含快捷键）始终完整可见；从后台回到前台时会重新校准输入区与键盘位置。

| 面板 | 作用 |
| --- | --- |
| 输入 | 写一行算式，回车计算；只写数值和单位时，用单选框确认它属于哪个物理量 |
| 计算 | 结果表：量、数值、分数、单位、依据（字母算式，如 `I = U / R`）；同一量有多种算法时**表格上方**给出单选按钮，选择后重新计算 |
| 历史记录 | 每条记录一张卡片：上行是算式、下行是结果摘要、右上角是时间。**单击**把这条当时算出的完整结果同步显示到「计算」面板（不重算，看到的就是当初那次）；**双击**回填输入框并重新计算；右键/长按可复制算式、复制结果、删除单条 |
| 公式表 | 按分类浏览全部公式；单击只选中，**点「复制」按钮（或右键菜单的复制项）才复制**等式，按钮行会显示刚复制的内容；点击不会改动输入框，需要填进去请点「插入」 |
| 单位表 | 同一量纲内换算；单击只选中，**点「复制」按钮（或右键菜单的复制项）才复制**该格内容（单位符号、数值、换算关系）；需要插入单位请点「插入」 |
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

**变量**：在面板里填写「字母 / 数值 / 单位」添加，或直接写 `x=1A`；引用时值自动代入，`x+b` 得 `3 A`，`x*2` 沿用单位。`Ctrl+Shift+字母` 也能把选中的结果存成一个变量（字母变量一律小写）。

**只写数值和单位时如何定位**：程序先按同一行已有的已知量收窄范围。例如 `2m,n=3` 只把 `2m` 认作绳端移动距离或物体上升高度（`h`、`s绳`），不会列出路程、力臂这些不相干的量；只剩一个可能时直接采用，不再询问。

当同一个量存在多条可用算式时（例如串联 `R = R1 + R2` 与并联 `R = R1·R2/(R1 + R2)`），计算面板**结果表上方**会列出这些算式，默认采用第一条，选中另一条即按新算式重新计算。选项的排列顺序固定按公式库顺序，切换选择时只改变勾选状态，不会因为「当前采用」而把某一项挪到最上面。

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
pip install -e .
physics-Calculation
```

`pip install -e .` 以 src 布局（`src/physics_calc`）可编辑安装，并注册 `physics-Calculation` 命令。也可以：

```bash
python run.py
# 或
python -m physics_calc
```

想在电脑上预览手机界面（三段式固定布局，窗口按 411×914 打开）：

```bash
python run_mobile.py          # 等价于 python run.py --mobile
```

Windows 上也可以直接双击 `run_mobile.bat`。真机（Android/iOS）启动时自动使用同一套手机布局，无需传参。手机端（含 `--mobile` 预览）会自动跟随系统深浅色：系统切换时界面、状态栏一起换色；桌面端默认保持浅色。调试时可用 `PHYSICS_CALC_THEME=dark` 或 `PHYSICS_CALC_THEME=light` 强制指定。

## 图标

`LOGO/Physics_Calculation.png`（1024×1024，带透明通道）是母版，各处图标都从它派生：

| 出现位置 | 实际使用的文件 |
| --- | --- |
| 窗口标题栏、任务栏、任务切换器 | `src/physics_calc/data/app.ico`（16/24/32/48/64/128/256 七档） |
| exe 文件图标、桌面与开始菜单快捷方式 | Nuitka `--windows-icon-from-ico=packaging/app.ico` |
| 安装程序自身、控制面板里的卸载项 | Inno Setup `SetupIconFile` → `packaging/app.ico` |
| Android 桌面图标 | `src/physics_calc/data/logo.png`（buildozer `icon.filename`） |

换 logo 后重新生成这三份文件即可：

```bash
python tools/make_icon.py LOGO/Physics_Calculation.png packaging/app.ico
cp LOGO/Physics_Calculation.png src/physics_calc/data/logo.png
cp packaging/app.ico src/physics_calc/data/app.ico
```

`tools/make_icon.py` 会把母版降采样成七档，按 ICO 容器格式拼进一个文件——只用 256px 单张时，任务栏那 16px 会明显发虚。

## 数据文件

首次运行自动生成：

- Windows：`%APPDATA%\PhysicsCalculation\`
- macOS / Linux：`~/.config/PhysicsCalculation/`
- 也可用环境变量 `PHYSICS_CALC_DATA` 指定目录

```
units.json      量纲 + 单位（含换算系数）
variables.json  物理量（符号、名称、量纲）
formulas.json   公式（名称、分类、等式、说明）
```

界面里新增/删除公式与单位时会先做完整校验（等式能否解析、符号是否已定义、单位量纲是否存在），有错逐条列出，不会写坏文件。用户没有改动过的文件随内置数据一起更新，改过的保持不变。

设置页的「文件」区可分别导入这三份 JSON：手机端通过系统原生文件选择器异步选择，取消选择不会阻塞应用或修改数据；选中文件后先与另外两份现有数据组合做一次完整校验，确认无误再覆盖用户目录里的对应文件并立即重载界面。导入的内容会被标记为自定义，之后升级时不会被内置数据覆盖；要恢复内置数据仍用设置页的「用内置数据覆盖」。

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

## 项目结构

```
Physics_Calculation/
├── pyproject.toml
├── run.py                      启动脚本
├── src/physics_calc/
│   ├── app.py                  应用入口（字体、样式、数据加载）
│   ├── __main__.py             python -m physics_calc
│   ├── core/
│   │   ├── numbers.py          Fraction 解析/格式化（分数、×10ⁿ）
│   │   ├── expr.py             表达式解析、有理函数化简、一元方程求解
│   │   ├── library.py          量纲/单位/物理量/公式注册表（JSON 驱动）
│   │   ├── solver.py           单公式求解 + 已知量正向推理
│   │   ├── command.py          输入行解析与执行（逗号/分号/不等式/换算）
│   │   ├── inequality.py       不等式分段求解与解集文字
│   │   └── storage.py          用户数据目录与 JSON 读写
│   ├── data/                   内置默认数据（打包时一并安装）
│   └── ui/
│       ├── main_window.py      主窗口、停靠面板、菜单与布局记忆
│       ├── panels.py           六个面板
│       ├── mathrender.py       分数线的绘制委托
│       └── theme.py            配色与 QSS
├── tests/                      核心逻辑测试
├── tools/                      截图与尺寸探测脚本
└── shots/                      界面截图
```

## 测试

```bash
python -m tests.test_core
```

生成界面截图（不弹窗）：

```bash
python tools/screenshot.py
```

## 打包

Windows 安装包与 Android APK 都由 GitHub Actions 生成，不需要在本地装 Nuitka / Inno Setup / Android SDK。

在仓库的 **Actions → 打包 Physics Calculation → Run workflow** 里选目标：

| target | 产物 |
| --- | --- |
| `windows` | `PhysicsCalculation-Windows-Setup` 里的 `Physics Calculation <版本> setup.exe` |
| `android` | `PhysicsCalculation-Android-APK` 里的 `PhysicsCalculation-<版本>-arm64.apk` |
| `both` | 两个作业并行跑，互不影响：一个失败不会连累另一个 |

流程只上传 Artifact，**不发 Release、不写回分支**。版本号取自 `src/physics_calc/__init__.py` 的 `__version__`，改完再点 Run workflow 即可。

- Windows：Nuitka 打出 `main.dist`，再由 Inno Setup 编译成安装包（脚本在 `.github/inno/PhysicsCalculation.iss`）。
- Android：`pyside6-android-deploy` + buildozer，使用 Qt 官方的 `android_aarch64` 轮子；Android 作业固定在 Python 3.11，因为官方轮子是 cp311 标签。
- **固定签名**：debug 包的签名由仓库自带的 `packaging/debug_keystore.b64` 提供，`packaging/android_build.py` 启动时无条件还原到 `~/.android/debug.keystore`，**不需要配置任何 GitHub Secret**，每次构建都是同一把钥匙（SHA1 `D9:05:B3:89:E7:E3:1B:37:03:4F:C8:F5:DC:18:88:D8:FB:FE:9B:8D`），新包可以直接覆盖安装。只在手机上还装着更早的「随机签名」旧包时需要先卸载一次：`adb uninstall org.physicsCalculation.physicsCalculation`。

本地手工打 Windows 包（可选）：

```bash
pip install nuitka PySide6==6.9.3
python -m nuitka --standalone --enable-plugin=pyside6 --windows-console-mode=disable ^
  --main=src/physics_calc/__main__.py --output-filename="Physics Calculation" ^
  --output-folder-name=main --include-package=physics_calc --include-package-data=physics_calc
ISCC.exe /DMyAppVersion=1.0.0 /DOutputBaseFilename="Physics Calculation 1.0.0 setup" ^
  /DMyAppExeName="Physics Calculation.exe" /DRepoRoot="%CD%" .github\inno\PhysicsCalculation.iss
```
