# AIMB-G3 眼镜控制教程 + 个人助手眼镜设计生产方案

> 基于你刚发的截图（2026-12-02）和本机实测。目标：用手上的样机说话 → 控制 云端执行通道 / 本机项目 → 给出做一款自有个人助手眼镜的路线。

## 0. 先认清你手上的设备

| 项目 | 实测/截图值 |
|---|---|
| 眼镜型号 | **AIMB-G3_46A5**（通用 AI 眼镜，非 Rokid AIUI） |
| 蓝牙 MAC | `17:11:32:9D:46:A5` |
| 固件 | `FW:1.40.01` |
| 眼镜 WiFi | `2607111730A01`（眼镜自身热点，用来传照片/视频/录音） |
| 电量 | 23%（先充电） |
| 配套 App | **Cyan Glasses** v1.0.6，开发者「国鑫 谢」，bundle `com.cyan.glasses.app` |
| App 能力 | 1:1 翻译、对话翻译、拍照、录像、**录音**、AI 语音聊天、数据同步 |

**关键判断**：这副眼镜走的是「眼镜 + 手机 App」架构，眼镜本身只做麦克风/摄像头/蓝牙音频，**没有公开的第三方 SDK**。所以“用眼镜控制 云端执行通道”有两条现实路径：

- **今天就能做**：眼镜录音 → App 保存到手机 → iOS 快捷指令把音频/文字送到你的 Mac 后端 → 云端执行通道。
- **要厂商配合才能做**：直接通过 BLE/Wi-Fi 协议控制眼镜（拍照、亮屏、TTS 回显）。这需要向 Cyan Glasses 厂商要 SDK/协议文档（隐私政策域名 `qingchengfurtureglasses.com` 是切入点）。

---

## 1. 网络：先让手机能找到你的电脑

你这台 Mac 当前局域网 IP：

```
en0: 172.20.10.19   掩码 255.255.255.240
```

这是 **172.20.10.x 网段，典型 iPhone 个人热点**。也就是说现在 Mac 大概率连着手机热点。两个必须知道的坑：

1. 手机作为热点时，**可以**访问 `172.20.10.19` 上的 Mac（前提是没开“阻断本地网络”）。
2. 但手机一旦连上眼镜的 WiFi 热点 `2607111730A01`，**热点/蜂窝与 WiFi 不能同时作为同一条链路**，Mac 可能掉线。

**推荐两种拓扑（选一个）**：

- **A｜同 Wi-Fi（最稳）**：Mac 和 iPhone 连同一个办公室/家里路由器，Mac IP 会变成 `192.168.x.x`，把 `apiBase` 改成那个 IP。
- **B｜手机热点 + 眼镜音频走蓝牙**：Mac 继续连手机热点 `172.20.10.19`，眼镜通过**蓝牙**把声音给手机，不要连眼镜的 WiFi 热点（只在导出录音时临时连）。这是当前样机最省事的方案。

验证：手机 Safari 打开 `http://172.20.10.19:8000/api/agent/config`，能看到 JSON 就通了。打不开就检查 Mac 防火墙是否放行 8000 端口。

---

## 2. 启动后端（5 分钟）

```bash
cd /Users/carol/云端执行通道/云端执行通道_Sync/2026-12-02-14-05-31/cloudsail-glasses/backend
python3 -m venv .venv && source .venv/bin/activate
pip install fastapi uvicorn python-dotenv
cp .env.example .env
# 至少填 LLM_KEY（语音转写 + 大模型 意图解析共用）
uvicorn main:app --host 0.0.0.0 --port 8000
```

自检：

```bash
curl http://127.0.0.1:8000/api/agent/config
# serverIp 应该回到 172.20.10.19，asrEnabled 应为 true
```

把 `pages/agent/index.ink`、`pages/index/index.ink` 里的 `apiBase` 改成 `http://172.20.10.19:8000`（或你换 Wi-Fi 后的新 IP）。

---

## 3. 教程：让眼镜说话控制 云端执行通道（无需 SDK，今天可用）

### 3.1 配对眼镜

1. App Store 打开 **Cyan Glasses**，开启蓝牙和本地网络权限。
2. 首页「我的眼镜」→ 选 `AIMB-G3_46A5` → 连接（截图里已连接，23% 电先充）。
3. 试一下「录音」按钮，说一句：“帮我给报价页加成本输入框，然后跑测试”。停止后录音会进 App 相册/录音列表。

### 3.2 用 iOS 快捷指令搭桥（关键一步）

新建快捷指令「眼镜→云端执行通道」，四个动作：

1. **接收共享内容 / 获取最新录音**（触发方式可设为“共享表单”或手动）。
2. **Base64 编码**（快捷指令内置“编码为 Base64”或使用“获取文件”→“转换为 Base64”）。
3. **获取 URL 内容**，POST 到 `http://172.20.10.19:8000/api/asr`：
   - 请求体 JSON：`{"audioBase64":"<上一步结果>","filename":"voice.m4a","lang":"zh"}`
   - 拿到返回 JSON 里的 `text`。
4. **获取 URL 内容**，POST 到 `/api/agent/plan`，body：`{"text":"<上一步 text>","source":"cyan-g3"}`；拿到 `planId` 和 `confirmText`。
5. **朗读文本** `confirmText`（眼镜蓝牙音频会从手机出来，你能听到确认语）。
6. 说“确认”或点眼镜按键 → 再 POST `/api/agent/execute`：`{"planId":"<...>","confirm":true}`。

> 更省事的做法：如果你不想接 ASR，可以直接在快捷指令里用系统“听写”把语音变成文字，跳过第 2–3 步，直接 POST `/api/agent/plan`。延迟更低。

### 3.3 接 云端执行通道 官方 Open API（推荐）

上一版用的是本地队列，这次可以走官方通道：

1. 到 **云端执行通道 开放平台**注册开发者账号，创建第三方应用（硬件接入 / Buddy App），拿到 `clientId`、`clientSecret`，配置回调地址。
2. 浏览器打开授权页（scope 至少包含 `user.task.invokable`）：

```
https://api.example.com/openapi/v2/authorize?response_type=code&client_id=<CLIENT_ID>&redirect_uri=<REDIRECT_URI>&scope=user.task.invokable%20user.task.readable&state=<随机串>
```

3. 回调拿到 `code`，换 token：

```bash
curl -X POST https://api.example.com/openapi/v2/token \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode 'grant_type=authorization_code' \
  --data-urlencode 'code=<CODE>' \
  --data-urlencode 'redirect_uri=<REDIRECT_URI>' \
  --data-urlencode 'client_id=<CLIENT_ID>' \
  --data-urlencode 'client_secret=<CLIENT_SECRET>'
```

4. 把返回的 `access_token` 填进 `backend/.env`：

```
EXEC_ADAPTER=openapi
EXEC_TOKEN=<access_token>
```

5. 重启后端。眼镜说出需求并确认后，后端会调 `POST /api/v2/tasks` 创建云任务；状态可用 `GET /api/agent/cloudtask/{task_id}` 代理查询（密钥不出后端）。

注意：`access_token` 有效期约 1 小时，需要保存 `refresh_token` 定期刷新。生产版本建议在后端加一个定时任务自动刷新；当前 Demo 先手动填。

### 3.4 想直接操作这台 Mac 上的项目：本机 CLI 网关

官方 Open API 创建的是**云端任务**；要操作你本机仓库，用 云端执行通道 Code CLI 的本地 HTTP API：

```bash
exec-runner --serve --port 8080 --session-id glasses
# 首次启动会打印密码，并写入 本地执行器配置文件
curl http://127.0.0.1:8080/api/v1/health -H 'X-Exec-Channel: 1' -H "Authorization: Bearer <密码>"
```

`.env` 改成：

```
EXEC_ADAPTER=desktop_cli
EXEC_DESKTOP_BASE=http://127.0.0.1:8080
EXEC_DESKTOP_KEY=<上面那个密码>
```

之后眼镜确认的任务会变成这台 Mac 上的 Agent run（`/api/v1/runs`），可以读写当前项目文件。安全上务必保留密码认证，**不要**用 `--auth none`。

### 3.5 备选：第三方执行网关 控制电脑

如果你想要“微信/Telegram 发消息就能操作电脑”的成熟开源方案，第三方执行网关（原 同类网关）更合适：

```bash
npm i -g exec-gateway
exec-gateway onboard --install-daemon
exec-gateway configure     # 接 大模型/大模型/本地推理，接 Telegram/WhatsApp 渠道
```

它支持文件读写、shell、浏览器自动化、技能生态，模型可换成 大模型/大模型/本地 本地推理。接法：让 第三方执行网关 调你后端的 `/api/agent/*`，或反向让后端把任务转发给 第三方执行网关 的网关。**不建议**让 第三方执行网关 和 云端执行通道 同时拿到无限制的文件权限——选一个做执行端。

---

## 4. 设计并生产一款「个人助手眼镜」（商业视角）

### 4.1 定位：别做第二个 Ray-Ban Meta

通用 AI 眼镜已经卷成红海，你的优势不是硬件，是**跨境贸易场景 + CloudSail/Fideight 信任协议**。建议定位：

> **面向工厂与外贸业务员的「现场信任眼镜」**：边看货边验货边报价，语音即录入 CRM，关键信息上链存证，资金托管按验收结果释放。

一句话卖点：**“看见货、说出价、签下约”三件事在一副眼镜上完成。**

### 4.2 产品分层（MVP → Pro）

| 层级 | 能力 | 对应你已有资产 |
|---|---|---|
| L1 记录 | 第一人称拍照/录像/录音，语音转写进 CRM | 现有 index 页 + `/api/visits` |
| L2 决策 | 现场报价、产线产能、客户意向洞察 | `/api/quote`、`/api/insight` |
| L3 信任 | AI 眼镜验货录像 → 存证 → 资金托管 | Fideight 协议 |
| L4 执行 | 语音派任务给 云端执行通道 自动改代码/文档 | 本次新增桥接 |

先做 L1+L2 的样机软件，L3 做差异化演示，L4 只做开发者版——别一上来塞进消费级产品。

### 4.3 硬件方案（务实路线）

- **不要从零画主板**。以 AIMB-G3 这类 ODM 白牌为基座：8MP 摄像头、双麦、扬声器、物理按键、BLE 5.x + Wi-Fi、锂电池。先定制固件和 App，验证场景。
- 需要厂商提供：BLE GATT 服务表、Wi-Fi 传输协议、录音文件格式、OTA 方式、按键事件定义。拿不到就只做「录音导出 + 手机桥接」路线（本教程第 3 节）。
- 第二代再考虑定制：低功耗 SoC（如恒玄/高通 AR 平台）、骨传导或定向扬声器、双麦降噪、LED 状态灯。
- 成本结构（**需供应商实际报价，以下只是量级**）：ODM 样机数千元级；小批量 500–1000 台会显著下降；模具/认证是一次性大头。别把 BOM 当卖点，卖的是工作流。

### 4.4 软件架构（可直接用现有仓库演进）

```
眼镜(麦克风/摄像头) ──BLE/WiFi──> 手机 App(Cyan 或自研)
      ──HTTPS(base64音频/文字)──> FastAPI 桥(本仓库 backend)
      ├─ 语音转写 / 大模型 意图解析
      ├─ 云端执行通道 Open API（云任务）或 桌面执行器 CLI（本地）
      └─ CloudSail 业务 API（报价/CRM/产能）
```

隐私加分项：录音只在请求中处理不落盘；所有写操作二次确认；不做人脸识别（已在 AGENTS.md 写死）。

### 4.5 12 周路线图

| 周 | 目标 | 交付 |
|---|---|---|
| 1–2 | 样机联通 | 按本教程跑通“说话→云端执行通道 任务” |
| 3–4 | 场景固化 | 拜访记录、报价、验货三个语音模板 |
| 5–6 | 信任闭环 | 验货录像哈希 → Fideight 存证 demo |
| 7–8 | 小批量试产 | 30–50 台 ODM 样机 + 定制 App 皮肤 |
| 9–10 | 认证与合规 | SRRC/CE/FCC（按销售地）、PIPL/GDPR 隐私评估 |
| 11–12 | 种子客户 | 找 3 家工厂/外贸团队试用，收数据定定价 |

**判断**：硬件是入场券，工作流和数据才是护城河。你更适合“卖铲子”——把这套语音信任协议做成 SDK/服务卖给眼镜厂商和工厂，而不是自己重资产造眼镜。

---

## 4.5 手机控制台（推荐入口）

后端启动后，手机浏览器直接打开：

```
http://<电脑局域网IP>:8000/
```

例如当前 `http://172.20.10.19:8000/`。这个页面会实时显示每个开关的真实状态（桥接模式、大模型、语音转写、令牌），并提供完整操作：

1. 顶部状态区告诉你“为什么还没连上”——`enhanced:false` 表示没配 Key，`adapter:queue` 表示任务只落文件、没触发 云端执行通道。
2. 输入或说出一句话 → 点「解析指令」→ 看到 AI 解析的动作和任务 → 点「确认执行」或「取消」。
3. 底部「任务队列」显示已派发的任务与状态。

配好 `.env` 后刷新页面，状态徽章会变成绿色，即表示大脑已接上。

## 5. 已知边界（必须承认）

- 我无法远程替你配对蓝牙、也不能直接拿到眼镜固件协议；第 3 节需要你在手机上点几下。
- Cyan Glasses 没有公开 SDK，所以“从电脑主动让眼镜显示/说话”暂时做不到；能做的主导是“眼镜说话 → 手机 → 电脑”。
- 官方 Open API 的 token 需要你在开放平台注册应用后授权；我没有你的 `clientId/clientSecret`，不能代你完成 OAuth。
- 云端执行通道 云任务跑在云端沙箱；要操作**本机项目**请用 `desktop_cli` 模式。
- 第三方执行网关 与 云端执行通道 不要同时开放全量文件权限，二选一做执行端。
