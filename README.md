# OneDrive 个人版下载器

![GitHub release (latest by date)](https://img.shields.io/github/v/release/goukey/onedrive-downloader?style=flat-square)

![软件浅色主题截图](screenshots/main.png)

![软件深色主题截图](screenshots/dark.png)

**专用于 OneDrive 个人版分享链接（`1drv.ms`）** 的批量下载工具。

> **v4.0.0 重大更新**：使用 **Rust + Tauri v2** 全面重构，Windows 绿色单文件体积从 ~18.7 MB 骤降至 **~4.7 MB**，冷启动秒开，并新增内置流式下载器（支持断点续传、并发与取消）。原 Python + PyQt6 版本（v3.0.0）保留在 `dev` 分支。

## 功能特性

- ✅ **新版 `1drv.ms` 链接解析**：逐跳解析重定向提前获取 `redeem`，直接调用 `GET` Graph v2.0 接口，兼容单文件与文件夹分享
- ✅ **自动分页与相对路径保留**：支持 `@odata.nextLink` 全量拉取，突破单目录 100 项限制；子目录保留 `rel_path` 避免同名文件覆盖
- ✅ **内置 Rust 流式下载器**：无需安装 Aria2 即可直接下载，默认 3 并发、`.part` Range 断点续传、实时百分比与速度、一键取消与打开下载目录
- ✅ **Aria2 RPC 推送 & 多格式导出**：支持连接测试、可选保存目录 (`dir`) 与线程数 (`split`)、单行复制直链、导出纯文本清单 (`.txt`) 或 Aria2 输入文件 (`aria2c -i`)
- ✅ **现代双主题 UI 与动态任务栏图标**：卡片式布局，支持浅色 / 深色 / 跟随系统主题切换，同步切换窗口与任务栏图标
- ✅ **效率与细节**：剪贴板自动识别与一键粘贴、最近 10 条解析历史、直链 1 小时过期倒计时与刷新、文件名实时筛选与排序、文件夹分组视图、Toast 轻提示、Shimmer 骨架屏、可折叠日志栏、快捷键（`Enter` 解析 / `Ctrl+F` 筛选 / `Ctrl+A` 全选）
- ✅ **安全与规范配置目录**：配置迁移至系统标准目录（Windows `%APPDATA%\onedrive-downloader`、macOS `~/Library/Application Support/onedrive-downloader`、Linux `~/.config/onedrive-downloader`），自动兼容读取旧版 `.onedrive_downloader/`，Linux 下配置文件权限 `0600`
- ✅ **静默检查更新**：启动时异步检测 GitHub Releases 新版本，不弹窗打扰

## 下载与使用

从 [Releases 页面](https://github.com/goukey/onedrive-downloader/releases) 下载对应平台的绿色版：

- **Windows**：`onedrive-downloader.exe`（双击即用，依赖系统 WebView2，Win10/11 自带）
- **Linux**：`*.AppImage`（`chmod +x` 后直接运行）
- **macOS**：`*.dmg`（拖入 Applications 使用；未公证版本首次打开需在系统设置中放行）

## 注意事项
- 获取的文件直链有效期约 1 小时，过期前可点击「刷新直链」重新解析
- ⚠️ **`xxx.sharepoint.com` 形式的商业版/教育版链接推荐使用** [OneDriveShareLinkPushAria2](https://github.com/gaowanliang/OneDriveShareLinkPushAria2)

## 项目结构
```text
├── src-tauri/
│   ├── Cargo.toml
│   ├── tauri.conf.json
│   ├── capabilities/default.json
│   └── src/
│       ├── main.rs        # Tauri 命令、更新检查与进度事件
│       ├── onedrive.rs    # 分享链接解析、分页与递归
│       ├── downloader.rs  # 内置并发流式下载器与断点续传
│       ├── aria2.rs       # Aria2 JSON-RPC 客户端
│       └── config.rs      # 系统标准配置目录与历史记录
└── dist/
    ├── index.html
    ├── styles.css
    ├── app.js
    └── icons/
```

## 致谢
代码参考了 [OneDriveShareLinkPushAria2](https://github.com/gaowanliang/OneDriveShareLinkPushAria2) [@gaowanliang](https://github.com/gaowanliang)

## 开源协议
MIT License
