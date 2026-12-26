# Windows 台前调度工具 (stage-manager-win)

轻量级 Windows 仿 macOS「台前调度（Stage Manager）」窗口管理工具，包含侧边窗口缩略栏、桌面抽屉、布局算法与单元测试。

> **状态说明**：当前为可用 v1 原型，后续计划参考 macOS Stage Manager 与 vivo 原子工作台持续打磨视觉与交互体验。

---

## 核心模块

- `app.py`：主入口与事件协调
- `stage_manager.py`：台前调度核心逻辑与窗口分组
- `dock_overlay.py`：悬浮侧边栏覆盖层
- `desktop_drawer.py`：桌面文件/快捷方式抽屉
- `layouts.py` / `test_layouts.py`：窗口布局计算与单元测试
- `win32_api.py`：Win32 底层窗口枚举、定位与层级封装
- `watchdog.py`：异常退出与窗口状态恢复保护

## 架构简图

```mermaid
flowchart LR
    A["app.py (主控)"] --> B["stage_manager.py (分组调度)"]
    A --> C["dock_overlay.py (侧边栏 UI)"]
    A --> D["desktop_drawer.py (桌面抽屉)"]
    B --> E["layouts.py (布局算法)"]
    B --> F["win32_api.py (Win32 API)"]
    G["watchdog.py (状态恢复)"] -.-> B
```

## 怎么下载与运行

1. 点击右上角绿色 **`<> Code`** → **`Download ZIP`** 解压（或 `git clone https://github.com/lutianze30-dotcom/stage-manager-win.git`）。
2. 确保 Windows 已安装 **Python 3.10+**。
3. 双击 **`启动台前调度.vbs`** 即可静默启动（或在终端运行 `python app.py`）。
4. 运行布局单元测试：`python -m unittest test_layouts.py`。

## 安全说明

- 不包含任何个人桌面路径配置（`_*_prefs.json` 等运行偏好均已在 `.gitignore` 中忽略）。

## License

MIT
