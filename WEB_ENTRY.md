# 掼蛋主界面 · 网页入口

双击根目录 `start_web.bat`，或在“项目总览”点击“打开网页”。服务就绪后打开 http://127.0.0.1:8766/。

- 停止：`stop_web.bat`；重启并加载后端/构建改动：`start_web.bat restart`。
- 只启动、不打开浏览器：`start_web.bat --no-browser`（旧参数 `nobrowser` 也可用）。
- 关闭网页不会停止服务；重复启动复用已有实例。日志在 `%LOCALAPPDATA%\ProjectHub\services`，总览详情可打开。
- 端口固定为 8766，遇到占用明确报错；不会自动换端口或按端口结束其他程序。
- 依赖沿用当前项目环境；缺少依赖按原项目说明准备，不在点击时自动安装或升级。
- 配置来源：`PROJECT_WEB.json`。修改入口、依赖或端口时同步配置与本说明。
- 本机共享控制器：`D:\Dev\Projects\Personal\project-hub`。这些薄脚本依赖此安装位置；在另一台电脑使用前需重新登记和生成脚本。
- Git 动态只表示代码提交活动，项目计划与验收仍以原项目文档为准。

统一入口使用 8766，保留原有局域网访问范围和单进程部署，不使用自动端口递增或 Flask reloader。

LLM 默认预设为 B.AI `deepseek-v4.1-flash` / `high` / 8192 输出 token。服务端进程需具备 `BAI_API_KEY`（兼容既有 `.env` 加载）；界面只填写环境变量名，不填写密钥。DeepSeek 官方使用 `DEEPSEEK_API_KEY`，旧配置继续兼容。变更环境变量后通过 `start_web.bat restart` 重启，确保 Project Hub 控制器启动的进程已继承该变量。

游戏「AI设置」、竞技场模型参数和评估实验室共用服务配置 schema；输出显示实际模型、延迟、用量和回退状态。游戏/竞技场右下角「分析此局面 · 教练」先冻结玩家视角，再发送问题和追问。界面区分引擎事实、算法估计和生成解释，不会自动落子。换局面时可重新冻结；旧追问仍绑定旧快照。

本轮验收记录及已知失败见 [RESEARCH_NOTES](docs/RESEARCH_NOTES.md#llm-framework-acceptance--2026-10-24)。
