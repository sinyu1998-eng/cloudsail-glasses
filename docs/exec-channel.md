# 眼镜语音编程 → 大模型 → 云端执行通道 接入说明

## 一句话架构

眼镜按键/唤醒 → 麦克风收音转文字 → 后端调用 大模型 变成结构化意图 → **眼镜上二次确认** → 云端执行通道 任务队列/Webhook → 结果回显 + 语音播报。

```
[眼镜]  SpeechRecognition / 手机端 ASR
   │  仅发送文字，不上传原始音频
   ▼
[电脑 FastAPI :8000]  /api/agent/plan  → 大模型（密钥只在这里）
   │  返回 planId + 任务摘要 + 确认语
   ▼
[眼镜] “确认请说确认” → /api/agent/execute
   ▼
[云端执行通道]  queue（inbox.jsonl） / webhook / cli
   │
   ▼
[眼镜]  一行结果 + 语音播报
```

## 安全边界（硬规则）

- 不静默录音：只按镜腿确认键、点屏或唤醒词触发；12 秒自动停止。
- 所有会“做事”的任务必须二次确认（口头“确认/取消”或点按钮），计划 180 秒过期。
- 语音**不能**产生任意 shell 命令：只有 `business.task` / `git.status` / `tests.run` 三个白名单动作。
- 测试命令来自 `CS_TEST_COMMAND` 环境变量，不来自语音。
- 大模型 只做意图解析；价格、交期、产量等数字仍走后端确定性计算。
- API Key、Webhook 地址、CLI 命令都只在后端，不下发眼镜端。

## 一、后端启动

```bash
cd backend
pip install fastapi uvicorn python-dotenv   # python-dotenv 可选，但推荐
cp .env.example .env
# 编辑 .env：填 LLM_KEY；其余保持默认即可先用 queue 模式
uvicorn main:app --host 0.0.0.0 --port 8000
```

电脑和眼镜/手机必须在同一 Wi-Fi。查看局域网 IP 后把 `pages/agent/index.ink` 与 `pages/index/index.ink` 里的 `apiBase` 改成 `http://<电脑IP>:8000`。

自检：

```bash
curl http://localhost:8000/api/agent/config
# {"adapter":"queue","enhanced":true,"model":"default",...}
```

## 二、Rokid AIUI 眼镜

1. 导入仓库为 Rokid Ink 小程序，`app.json` 已注册 `pages/agent/index`。
2. 首页说“编程”“写代码”或“云端执行通道”会跳到语音编程页；也可直接点镜腿确认键后在首页说完整需求。
3. 在语音编程页按确认键说话，例如：
   - “帮我给报价页加一个成本输入框，并跑测试”
   - “看看仓库状态”
4. 大模型 解析后屏幕显示任务摘要和确认语；说“确认”执行，说“取消”放弃。
5. 结果只在眼镜屏显示 1–2 行，并语音播报。

## 三、通用 AI 眼镜 / 非 Rokid 硬件

通用眼镜本身通常只做蓝牙音频，真正的联网和 ASR 在配套手机 App 上。参考实现见 `bridge/generic/VoiceBridgeActivity.kt`（Android `SpeechRecognizer` + `HttpURLConnection`，最小可跑骨架）。

手机 App 只做两件事：

1. 系统 ASR 拿到文字；
2. 按下面协议 POST 到后端。

协议（无需 Rokid SDK）：

```bash
# 1) 生成意图（不会执行任何操作）
curl -X POST http://<电脑IP>:8000/api/agent/plan \
  -H 'Content-Type: application/json' \
  -H 'X-Voice-Token: <可选共享密钥>' \
  -d '{"text":"帮我重构报价模块并跑测试","source":"generic"}'

# 返回示例
# {"planId":"a1b2c3d4e5f6","action":"business.task","task":"重构报价模块并跑测试",
#  "confirmText":"将让 云端执行通道：重构报价模块并跑测试。确认请说“确认”。","engine":"大模型"}

# 2) 用户确认后执行
curl -X POST http://<电脑IP>:8000/api/agent/execute \
  -H 'Content-Type: application/json' \
  -H 'X-Voice-Token: <可选共享密钥>' \
  -d '{"planId":"a1b2c3d4e5f6","confirm":true}'
```

如果眼镜端没有 ASR，也可在手机端接任意 ASR 服务，把转写文本按同样格式送来；后端不接收也不保存原始音频。

### 眼镜录音直接转文字（无需 Rokid SDK）

Cyan Glasses / 通用眼镜的配套 App 录完音后，用 iOS 快捷指令把录音文件 base64 后 POST 到：

```bash
curl -X POST http://<电脑IP>:8000/api/asr \
  -H 'Content-Type: application/json' \
  -d '{"audioBase64":"<文件base64>","filename":"voice.m4a","lang":"zh"}'
# {"text":"帮我重构报价模块并跑测试","lang":"zh"}
```

转写走 LLM 语音转写（`LLM_KEY`），音频只在该次请求中处理，**不落盘**。拿到 `text` 后再走上面的 `/api/agent/plan` → 确认 → `/api/agent/execute`。

## 四、云端执行通道 五种触发模式

配置在 `backend/.env` 的 `EXEC_ADAPTER`：

| 模式 | 行为 | 适用 |
|---|---|---|
| `openapi`（推荐） | 调**官方 Open API** `POST /api/v2/tasks` 创建云任务，返回 task_id | 真正让 云端执行通道 执行，官方通道 |
| `desktop_cli` | 调本机 `exec-runner --serve` 的 `/api/v1/runs`，在这台 Mac 上派发 Agent | 要操作本地文件/项目 |
| `queue`（默认） | 任务写入 `backend/inbox.jsonl`，状态 `pending` | 最稳、可审计；无需任何凭据 |
| `webhook` | POST JSON 到 `EXEC_WEBHOOK_URL`；不通时自动落队列 | 已有自动化入口 |
| `cli` | 执行 `EXEC_CLI_TEMPLATE`，`{task}` 替换为任务文本；失败自动落队列 | 任意本地命令模板 |

官方 Open API 需要：`clientId`/`clientSecret` → OAuth 2.1 授权（scope 含 `user.task.invokable`）→ `access_token` → 填入 `EXEC_TOKEN`。详见 `docs/glasses-control-tutorial.md`。
`desktop_cli` 需要先跑 `exec-runner --serve --port 8080 --session-id glasses`，密码在 `本地执行器配置文件`，填入 `EXEC_DESKTOP_KEY`。

说明：云端执行通道 目前没有公开的“直接控制运行中会话”的本地 API，所以这里用**任务队列 + Webhook**做桥接，不是向 云端执行通道 进程注入指令。这反而是优点：任务可审计、可回溯、不会误触当前对话。

Webhook 收到的 JSON：

```json
{"id":"VT1A2B3C4D","ts":1764600000,"source":"rokid","action":"business.task","task":"重构报价模块","status":"pending"}
```

云端执行通道 侧消费示例（任选一种）：

- 在你的 云端执行通道 定时任务里轮询 `GET http://localhost:8000/api/agent/tasks`，对 `status=pending` 的任务执行，然后回写状态；
- 或直接读 `backend/inbox.jsonl`，处理完成后把该行 `status` 改为 `done`（或另写回执文件）。

## 五、验证清单

- [ ] `/api/agent/config` 返回 `enhanced: true`，`adapter` 与 `.env` 一致。
- [ ] 说一句话后 `/api/agent/plan` 返回的 `engine` 为 `大模型`；删掉 Key 时应为 `local` 且仍能生成计划。
- [ ] 未带 `confirm` 调用 `/api/agent/execute` 返回 409；传 `confirm:false` 则取消计划。
- [ ] 确认后队列里出现一条 `pending` 任务，眼镜收到“任务已入队 ×× ✓”。
- [ ] 说“取消”后计划作废，队列不新增任务。
- [ ] 断网时眼镜显示“规划失败/网络失败”，不会静默丢数据。
- [ ] 重复说“看看仓库状态”不会触发任何写操作。

## 六、已知限制

- Rokid Ink 的 `SpeechRecognition` / `LanguageModel` 可用性取决于设备固件与 Rokid 开发者账号；不可用时会走后端兜底。
- 照片里这副眼镜更像通用 AI 眼镜，不一定跑 Rokid AIUI；非 Rokid 硬件需要按第三节配一个手机桥接 App。
- 大模型 解析质量受口述清晰度影响；关键任务请务必听一遍确认语再确认。
- `business.task` 只是把任务交给 云端执行通道，不会自动改动仓库；真正的代码改动仍由 云端执行通道 在你确认后完成。
