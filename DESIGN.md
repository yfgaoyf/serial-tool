# Serial Tool 详细设计说明

> 版本：v1.3.0 · 作者：高艳峰 · 日期：2026-05-11
> 项目定位：Apple 风格 Windows 串口调试助手，单文件可执行，零环境依赖。

---

## 1. 总体架构

```
┌────────────────────────────────────────────────────┐
│ main.py    (入口 / QApplication / 加载 QSS / 图标) │
└─────────────────────────┬──────────────────────────┘
                          │
          ┌───────────────▼────────────────┐
          │  app/main_shell.py  MainShell  │
          │  ─ 无边框窗口 + Win 风格标题栏 │
          │  ─ QTabWidget 多会话管理       │
          │  ─ Ctrl+T/W/Tab/F2 快捷键      │
          └───────────────┬────────────────┘
                          │ 每个 Tab 是一个
          ┌───────────────▼────────────────────────┐
          │  app/window.py    SerialToolWindow     │
          │  ─ 串口参数 / 接收区 / 发送区 / 菜单   │
          │  ─ embedded=True 时嵌入 Tab            │
          │  ─ embedded=False 时独立 QMainWindow   │
          └───────────────┬────────────────────────┘
                          │ 启动后台
          ┌───────────────▼────────────────┐
          │  serial_worker.SerialReadWorker│
          │  ─ QThread 子类               │
          │  ─ 非阻塞读 + 信号槽派发数据  │
          └────────────────────────────────┘
```

### 模块职责

| 模块 | 角色 | 关键类/函数 |
|---|---|---|
| `main.py` | 进程入口 | 创建 QApplication、加载 QSS、注册图标、`MainShell()` |
| `app/__init__.py` | 包标记 | 空 |
| `app/constants.py` | 元信息 + 默认值 | `APP_VERSION`、`APP_FEATURES`、`APP_CHANGELOG`、波特率/校验位/时间戳格式列表 |
| `app/utils.py` | UI 小工具 | `make_card()` 生成圆角阴影卡片 |
| `app/main_shell.py` | 多会话外壳 | `MainShell`、`new_tab()`、`_install_close_button()`、`_on_tab_changed()` |
| `app/window.py` | 单会话主窗口 | `SerialToolWindow`、菜单栏构建、收发流水线、对话框 |
| `serial_worker.py` | 后台线程 | `SerialReadWorker.data_received` 信号、轮询读取 |
| `styles/apple.qss` | 主题 | Apple 简洁风 + Windows 控制按钮 |
| `assets/serial.ico` | 应用图标 | 任务栏与 exe 图标 |
| `SerialTool.spec` | 打包描述 | PyInstaller 单文件配置 |

---

## 2. 关键设计决策

### 2.1 多会话标签 = 多个 SerialToolWindow

**为什么不重写一个会话面板组件？**
SerialToolWindow 已经把"参数选择 + 收发 + 菜单"完整封装；引入 `embedded=True` 让它既能作为独立窗口又能嵌入 Tab，避免双份代码。

**实现要点：**
- `embedded=True` 时不调 `setWindowFlags`、不绘制自己的标题栏
- 菜单栏 `_menu_bar` 仍然构造，但**不直接 setMenuBar 到自己**——保留引用，让 Shell 接管挂载位置
- 文件菜单中"新建窗口/关闭窗口"在 embedded 模式自动改名为"新建标签/关闭标签"，并改走 `shell.new_tab()` 通道

### 2.2 标签切换时菜单栏的"再宿主"

**问题：** 每个 Tab 自带菜单栏，但 Shell 顶部只能显示一份。

**解决方案：** `_on_tab_changed(index)` 中：
1. 把上一个 menu_bar `setParent(None)` 摘下（不销毁，保留对象）
2. 把新 Tab 的 menu_bar `setParent(self._menu_holder)` + `addWidget` 挂入

**关键陷阱：**
- 不能 `deleteLater()`：切回旧 Tab 时菜单就空了
- 不能直接复用同一个全局 menu_bar：每个 Tab 的菜单回调要绑定到自己 session 的方法，否则操作会作用错对象

### 2.3 Tab 关闭按钮：QSS + 自定义按钮双保险

**问题：** Qt 的 `QTabBar::close-button` 在某些主题下默认 × 渲染不稳定；纯 QSS `image: url(...)` 又需要打包资源文件。

**最终方案：** Python 端用 `QTabBar.setTabButton(idx, RightSide, btn)` 装一个自定义 `QPushButton("✕")`：
- 视觉 100% 可控（QSS 设 hover 红 #FF3B30）
- 闭包捕获 widget 引用，每次点击实时 `indexOf` —— 解决拖动后 index 失效问题

### 2.4 非阻塞串口读取

**SerialReadWorker** = `QThread` 子类
- `serial.Serial(timeout=0)`：read 立即返回，不阻塞线程退出
- 自循环 + `QThread.msleep(5)` 控制 CPU 占用
- 通过 `pyqtSignal(bytes)` 把数据交给主线程渲染（**Qt 跨线程信号天然线程安全**）

### 2.5 接收数据热路径优化

**`SerialToolWindow._on_data_received(data)`** 是性能关键路径：

| 模式 | 策略 |
|---|---|
| 暂停接收 | 写入 `_rx_paused_buffer`（环形，超 2 MiB 丢最旧），不刷 UI |
| HEX 模式 | 整段直出，无行概念 |
| ASCII 模式 | 行缓冲：等收到 `\n` 才整行打时间戳，避免一次多行被打成多个时间戳 |
| 不完整行兜底 | 超 1 秒或超 512 字节强制吐出，防显示卡死 |

### 2.6 自定义无边框窗口

**为什么不用系统标题栏？**
要按 Windows 风格自绘按钮（─ ▢ ✕，hover 红 #E81123），且与 Apple 风格内容区统一视觉。

**拖动实现：**
```
press:  drag_pos = globalPos - frameGeometry.topLeft()
move:   self.move(globalPos - drag_pos)
```
保持鼠标贴在标题栏同一像素上，平滑跟随。

**最大化切换：** 用 Unicode 字符 `▢ (U+25A1)` 与 `❐ (U+2750)` 切换图标，避免依赖图片资源。

---

## 3. 数据流

### 3.1 接收流水线
```
物理串口 → pyserial.read(N)            (SerialReadWorker 线程)
         → emit data_received(bytes)
         → _on_data_received           (主线程槽)
            ├─ 暂停？→ 写后台缓冲
            ├─ HEX？  → 转 "AA BB CC" 整段输出
            └─ ASCII？→ 行缓冲 → 按 \n 切 → 打时间戳 → insertPlainText
         → 自动滚动 / 计数器更新
```

### 3.2 发送流水线
```
用户按下"发送" / Ctrl+Enter / 定时触发
   → _send_now()
      ├─ HEX 模式？  → 解析 "AA BB CC" → bytes
      └─ ASCII 模式？→ 按 newline 选项追加 \r\n
   → ser.write(payload)
   → 显示发送回显（带 »  时间戳）
   → 计数器更新
```

### 3.3 配置持久化

`QSettings`（注册表 `HKCU\Software\YourCompany\SerialTool`）保存：
- 自定义波特率列表
- 高级参数索引（数据位 / 校验 / 停止位 / 流控）
- 显示选项（HEX 收发 / 时间戳 / 自动滚动 / 换行）
- 时间戳格式
- 快捷命令分组与列表

---

## 4. UI 布局规范

| 区域 | 约束 |
|---|---|
| 标题栏 | 固定高度 36px，左侧标题 + 右侧三按钮（46×36） |
| 菜单栏 | 高度自适应，`_menu_holder` 占位 |
| Tab 栏 | 圆角 8px，min-width 90px，右侧 `+` 按钮 28×24 |
| 内容区 | 左侧参数面板（固定 280px）+ 右侧收发卡片（自适应），间距 14px |
| 卡片 | `make_card()` 圆角 12 + 浅阴影，内边距 16/14/16/14 |
| 主色 | 主蓝 #007AFF · 危险红 #FF3B30 · 标题黑 #1C1C1E · 灰文 #8E8E93 |

---

## 5. 完整快捷键体系

详见运行时「帮助 → 快捷键定义」(F1)。共 17 项，覆盖 6 个分类（文件/配置/视图/工具/查找/帮助）。

源码：[`window.py:_shortcut_definitions`](app/window.py)

---

## 6. 打包发布

### 6.1 spec 关键设置

```python
collect_all('serial')        # 把 pyserial 全部收齐（含 Windows 平台子模块）
hiddenimports += [
    'serial.tools.list_ports_windows',
    'serial.serialwin32',
    'serial.win32',
]
excludes = ['tkinter', 'PyQt5', 'PySide2', 'PySide6',
            'matplotlib', 'numpy', 'pandas', 'scipy']
upx=True, console=False, icon='assets/serial.ico'
```

### 6.2 打包命令

```powershell
pyinstaller SerialTool.spec --clean --noconfirm
```

### 6.3 产物

| 文件 | 大小 | 说明 |
|---|---|---|
| `dist/SerialTool.exe` | ~35 MB | 单文件，含 Python 运行时 + Qt 全部依赖 + pyserial |

---

## 7. 编码与日志

- 源代码统一 UTF-8（Python 3.13 默认）
- ASCII 接收模式 `decode("utf-8", errors="replace")`，失败 fallback `latin-1`
- HEX 模式与字节计数器使用 `len(bytes)`
- 日志文件：`serial_log_<timestamp>.txt`（用户主动保存）

---

## 8. 测试策略

### 冒烟测试（offscreen 平台）
开发期通过临时 `_smoke_*.py` 脚本验证：
- 元信息常量完整性
- Shell 标签创建 / 关闭按钮可点 / 菜单挂载
- 快捷键清单 ≥ 15 条且关键键齐全
- About 引用了 `APP_FEATURES` / `APP_CHANGELOG`

### 手动验证清单
- [ ] 双击 `SerialTool.exe` 启动 < 3 秒
- [ ] "+" 新建 Tab、× 关闭 Tab、Ctrl+T/W 快捷键正常
- [ ] 拖动 Tab 后再点关闭仍指向正确 Tab
- [ ] 各菜单项的快捷键在主菜单栏可见
- [ ] F1 弹出快捷键表，关于对话框显示版本/作者/功能/历史
- [ ] 连接真实串口收发 ASCII / HEX 数据
- [ ] 暂停 → 累积 → 恢复，数据完整回放
