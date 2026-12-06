# 掼蛋主界面 · 网页入口

邀请制公网入口：[guandan.my1ab.fyi](https://guandan.my1ab.fyi)。应用运行于成都，专用 Cloudflare Tunnel 提供 HTTPS。当前功能验收及未通过项见下方研究记录；网页可访问不代表全部发布门槛已通过。

2026-10-28 首版：算法练习与真人同桌已完成运行验收。成都到 B.AI 的 TLS 连接未通过；按用户决定保留接入框架，暂不新增海外出口，后续更换服务商再验收公网模型对战与问答。选择 B.AI 的公网请求当前可能超时并合法回退，失败调用仍按已说明的规则计入额度；普通算法对战不调用模型。

新版产品在 `codex/product-v1` 独立预览。它使用隔离账号与数据，通过 Project Hub 的同一管理器占用本机 8766。默认本机登记和公网仍沿现有入口。 [新版功能、预览与发布计划](docs/ARCHITECTURE.md#product-v1)

双击根目录 `start_web.bat`，或在“项目总览”点击“打开网页”。服务就绪后打开 http://127.0.0.1:8766/。

- 停止：`stop_web.bat`；重启并加载后端/构建改动：`start_web.bat restart`。
- 只启动、不打开浏览器：`start_web.bat --no-browser`（旧参数 `nobrowser` 也可用）。
- 关闭网页不会停止服务；重复启动复用已有实例。日志在 `%LOCALAPPDATA%\ProjectHub\services`，总览详情可打开。
- 端口固定为 8766，遇到占用明确报错；不会自动换端口或按端口结束其他程序。
- 依赖沿用当前项目环境；缺少依赖按原项目说明准备，不在点击时自动安装或升级。
- 配置来源：`PROJECT_WEB.json`。修改入口、依赖或端口时同步配置与本说明。
- 本机共享控制器：`D:\Dev\Projects\Personal\project-hub`。这些薄脚本依赖此安装位置；在另一台电脑使用前需重新登记和生成脚本。
- Git 动态只表示代码提交活动，项目计划与验收仍以原项目文档为准。

统一入口使用 127.0.0.1:8766，运行 `guandan.service.web:create_app()`；不自动递增端口，不启用 reloader。公网入口独立于 Project Hub，使用 Gunicorn 单 worker、8 HTTP 线程、一个计算进程。

首次启动生成独立的 `instance/service/app.sqlite`、加密主密钥、会话密钥和 `private/admin-invite.txt`。管理员在 `/login` 一次性兑换邀请后，可在管理页邀请普通用户、停用账号或重置密码。原 `config.json` 导入为管理员默认值，原评测库复制为服务的管理历史；不改写研究原库。密钥丢失时应恢复独立私有备份，不能重新生成以覆盖旧凭证。

LLM 默认预设为 B.AI `deepseek-v4.1-flash` / `high` / 8192 输出 token。用户在个人设置明确选择站点额度或个人 Key；个人 Key 只在 HTTPS/本机连接提交后加密保存，可替换、撤销。站点 `BAI_API_KEY` 仍来自服务进程环境（本机兼容既有 `.env`）；服务地址、白名单和环境变量映射只有管理员可改。个人/站点来源失败时不自动互相切换。标准档最多 60 秒、一次瞬时重试；快速档为可选 low，尚不宣称更强或同等质量。

大厅创建独立练习或邀请牌桌；真人选座准备后由房主开局，空位补 AI。房间选择 LLM 时默认 P1 为 B.AI，其余 AI 为 MC-fast；开局前房主确认付款来源。真人回合 120 秒，离线 30 秒后合法托管，全部真人离线暂停；服务重启后须房主恢复，未完成的付费调用不自动重试。

游戏、竞技场和仅管理员可用的 Eval Lab 共用服务模型白名单。游戏/竞技场右下角「分析此局面 · 教练」冻结本人视角，后台任务返回后可追问；出牌、过牌、还贡或换局后显示旧快照提示，不会自动落子。个人设置展示调用用量，未知费用保持未知。

当前后端验收与部署状态见 [RESEARCH_NOTES](docs/RESEARCH_NOTES.md#backend-contract-v2--2026-10-28)，服务合同及前端开发隔离见 [ARCHITECTURE §12](docs/ARCHITECTURE.md#12-backend-contract-v2--modular-monolith)。新客户端使用 `/api/v1`、Cookie/CSRF、统一异步任务及版本化局面；OpenAPI 与合成样例位于 `contracts/`。现有网页继续使用，新前端尚未替换。开发测试安装 `requirements-dev.txt`，生产使用已锁定的 deploy/requirements.lock。历史 LLM 回执不能代替当前版本验收。

公网管理员初始化：在服务器 `/opt/guandan/current` 运行 `runuser -u guandan -- /opt/guandan/venv/bin/python -m guandan.service.manage invite --data /var/lib/guandan --role admin`。一次性邀请写入 `/var/lib/guandan/private/latest-invite.txt`，7 天有效，在 `/login` 填入并自行设置账号密码；不要把邀请或私有文件放进 Git。当前操作员交付副本在本机 `instance/service/private/public-owner-invite.txt`。

验收普通账号已停用、验收个人 Key 已撤销。为避免首次接管前锁死站点，保留一个私有恢复管理员；兑换自己的管理员邀请后可在管理页停用它。生产数据与主密钥备份、恢复和代码回滚的步骤见 [ARCHITECTURE §11](docs/ARCHITECTURE.md#11-public-service-v1)。
