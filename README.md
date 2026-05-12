# Serial Tool

> Apple 风格的 Windows 串口调试助手 · 基于 PyQt6 + pyserial
> 版本：**v1.3.1** · 作者：高艳峰

一款轻量、美观、可扩展的串口调试工具，支持多会话并行、仿 SecureCRT 的会话管理器、HEX/ASCII 互转、日志过滤与定时发送，适用于嵌入式开发、硬件联调与协议分析。

---

## ✨ 特性一览

- 🍎 **Apple 风格 UI**：圆角卡片 + 磨砂风 QSS 主题，Windows 原生窗口控件
- 🗂 **多会话并行**：单窗口承载多个串口会话，支持标签拖动排序、右键重命名
- 🖥 **V2 会话管理器**：仿 SecureCRT 风格的侧边栏会话树，支持自动保存/重连
- 🔁 **HEX / ASCII 双模式**：接收与发送可独立切换，支持时间戳、换行追加
- ⏱ **定时循环发送**：发送区支持毫秒级定时循环发送
- 🔍 **日志过滤器**：正则 / 关键字双模式高亮与筛选
- ⏸ **暂停/恢复接收**：带 2 MiB 环形后台缓冲，恢复后完整回放
- ⌨ **全键盘操作**：17+ 快捷键覆盖全部核心功能，按 `F1` 查看
- 📦 **单文件 EXE**：PyInstaller 打包，绿色免安装，零环境依赖

---

## 📸 运行截图

![Serial Tool 主界面](docs/screenshots/screenshot-20260512-202730.png)

---

## 🚀 快速开始

### 方式一：直接下载可执行文件（推荐）

前往 [Releases](../../releases) 页面下载：

- `SerialTool_Portable_v1.3.x.exe` —— 绿色便携版，双击即用
- `SerialTool_Setup_v1.3.x.exe` —— Inno Setup 安装包

### 方式二：源码运行

```bash
# 1. 克隆仓库
git clone https://github.com/<your-name>/serial-tool.git
cd serial-tool

# 2. 创建虚拟环境（可选但推荐）
python -m venv .venv
.venv\Scripts\activate

# 3. 安装依赖
pip install -r requirements.txt

# 4. 启动程序
python main.py              # 经典模式（默认）
python main.py --v2         # V2 会话管理模式
python main.py --classic    # 显式指定经典模式
```

---

## 🖥 系统要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 (1809+) / Windows 11，**64-bit** |
| Python | ≥ 3.10（源码运行时需要） |
| 运行库 | [VC++ 2015–2022 Redistributable (x64)](https://aka.ms/vs/17/release/vc_redist.x64.exe)（大多数机器自带） |
| 内存 | ≥ 100 MB |
| 磁盘 | ≥ 80 MB |

> ⚠️ PyQt6 已停止对 Windows 7 / 8 / 8.1 的支持。

---

## 📦 依赖清单

```
PyQt6>=6.5.0
pyserial>=3.5
pyte>=0.8.2
```

---

## 🗂 项目结构

```
serial-tool/
├── main.py                 # 程序入口（QApplication / 参数解析）
├── serial_worker.py        # 非阻塞串口读线程（QThread）
├── requirements.txt
├── app/                    # v1.3 经典模式
│   ├── main_shell.py       # 多会话外壳 + Tab 管理
│   ├── window.py           # 单会话主窗口
│   ├── constants.py        # 元信息 / 默认值
│   ├── i18n.py             # 国际化
│   └── utils.py
├── app_v2/                 # V2 分支（仿 SecureCRT）
│   ├── v2_window.py        # V2 主窗口
│   ├── session_manager.py  # 会话树管理器
│   ├── terminal_view.py    # 终端视图（pyte）
│   ├── auto_reconnect.py   # 自动重连
│   └── ...
├── styles/apple.qss        # Apple 风格主题
├── assets/serial.ico       # 应用图标
├── tools/make_icon.py      # 图标生成脚本
├── SerialTool.spec         # PyInstaller 单文件配置
├── installer.iss           # Inno Setup 安装包脚本
├── sign.ps1                # 代码签名脚本
├── DESIGN.md               # 详细设计说明
├── BUILD_INSTALLER.md      # 构建与签名指南
└── RELEASE_NOTES.md        # 发布说明
```

---

## ⌨ 快捷键速查

| 类别 | 快捷键 | 功能 |
|---|---|---|
| 文件 | `Ctrl+T` / `Ctrl+W` | 新建 / 关闭标签 |
| 文件 | `Ctrl+Tab` | 切换下一个标签 |
| 文件 | `F2` | 重命名当前标签 |
| 配置 | `Ctrl+O` | 打开 / 关闭串口 |
| 配置 | `F5` | 刷新串口列表 |
| 配置 | `Ctrl+Shift+F` | 自动扫描可用串口 |
| 配置 | `Ctrl+Shift+B` | 添加自定义波特率 |
| 工具 | `Ctrl+S` | 保存日志 |
| 工具 | `Ctrl+L` / `Ctrl+Shift+L` | 清空接收 / 发送 |
| 工具 | `Ctrl+P` | 暂停 / 恢复接收 |
| 查找 | `Ctrl+F` | 查找 |
| 查找 | `Ctrl+Shift+K` | 过滤设置 |
| 帮助 | `F1` | 快捷键定义 |

---

## 🔨 从源码打包

```bash
# 1. 安装 PyInstaller
pip install pyinstaller

# 2. 单文件打包
pyinstaller SerialTool.spec

# 3. 产物位于 dist/SerialTool.exe
```

更多内容（代码签名、Inno Setup 安装包制作）请参阅 [BUILD_INSTALLER.md](BUILD_INSTALLER.md)。

---

## 📚 文档

- [DESIGN.md](DESIGN.md) —— 详细架构设计说明
- [RELEASE_NOTES.md](RELEASE_NOTES.md) —— 历版发布说明
- [BUILD_INSTALLER.md](BUILD_INSTALLER.md) —— 打包与签名指南
- [AV_EXCEPTION_REQUEST.md](AV_EXCEPTION_REQUEST.md) —— 杀毒软件误报说明

---

## 🤝 贡献

欢迎提交 Issue 与 Pull Request！

1. Fork 本仓库
2. 创建特性分支：`git checkout -b feature/your-feature`
3. 提交更改：`git commit -m 'feat: add your feature'`
4. 推送分支：`git push origin feature/your-feature`
5. 发起 Pull Request

---

## 📄 许可证

本项目采用 [MIT License](LICENSE) 开源。

---

## 🙋 联系作者

- 作者：**高艳峰**
- 反馈渠道：请通过 GitHub Issues 提交
