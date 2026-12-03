# 任意蓝牙设备 → CloudSail 语音交互

## 核心思路

**不连眼镜，连手机。** 手机是中枢，蓝牙设备只是"麦克风 + 扬声器"。

```
蓝牙耳机/耳麦/眼镜（说话 + 听声音）
        ↓ 蓝牙 HFP 音频
手机（Siri/快捷指令：原生听写 → 发一个 HTTP 请求 → 原生朗读）
        ↓ Wi-Fi / 热点
Mac 后端 172.20.10.19:8000 → 解析意图 → 确认 → 云端执行通道
```

为什么这样设计：
- **不挑设备**：AirPods、普通蓝牙耳机、蓝牙耳麦、AIMB-G3 眼镜——只要手机能当音频设备用就行。
- **不用厂商 SDK**：Cyan Glasses 没有公开 SDK，但蓝牙音频是通用协议，绕过它。
- **识别用手机原生**：中文听写质量好、离线也能用，不需要 语音转写、不需要 Key。
- **零密钥下发**：所有配置和密钥只在 Mac 后端。

## 一、先把后端跑起来

在 Mac 上（当前已启动，如重启请用）：

```bash
cd cloudsail-glasses/backend
python3 -m uvicorn main:app --host 0.0.0.0 --port 8000
```

确认可达：

```bash
curl http://172.20.10.19:8000/api/voice/turn \
  -H 'Content-Type: application/json' \
  -d '{"text":"看看仓库状态","source":"bluetooth"}'
```

返回示例（说明链路通了）：

```json
{"speak":"即将查看仓库状态。确认请说确认，取消请说取消。",
 "state":"await_confirm","planId":"...","action":"git.status",...}
```

> IP 会变：Mac 连的是 iPhone 热点（172.20.10.x 网段）。换网络后用 `/api/agent/config` 的 `serverIp` 更新快捷指令里的地址。

## 二、iOS 快捷指令搭建（3 个动作）

打开"快捷指令"App，新建一个快捷指令，命名 **CloudSail**，加以下动作：

### 动作 1：听写文本
- 搜索并添加 **"听写文本"**（Dictate Text）
- 这一步会调用手机麦克风；**戴着的蓝牙耳机会自动接管输入**，你说的话从耳机麦克风进手机

### 动作 2：获取 URL 内容
- 添加 **"获取 URL 内容"**（Get Contents of URL）
- URL 填：`http://172.20.10.19:8000/api/voice/turn`
- 方法：**POST**
- 请求体：**JSON**，添加两个字段：
  - `text` → 选择"魔法变量"里的 **听写文本**
  - `source` → 填 `bluetooth`
- 打开"内容类型 = JSON"

### 动作 3：从 JSON 取 speak 并朗读
- 添加 **"获取字典值"**（Get Dictionary Value），键填 `speak`，取值对象为"URL 内容"
- 添加 **"朗读文本"**（Speak Text），内容为上一步的结果
- 声音会从当前蓝牙音频设备播出

### 怎么用（两轮对话）
1. 触发快捷指令 → 对着耳机说"**帮我给报价页加个成本输入框**" → 耳机里回："即将修改报价页……确认请说确认"
2. 再说"**确认**" → 耳机里回："已执行，任务已入队 VTXXXX ✓"

说"取消"则撤销。确认语在 Mac 后端生成，手机只负责念。

## 三、怎么触发快捷指令（关键）

| 方式 | 操作 | 适合 |
|---|---|---|
| **Siri 唤起（推荐）** | 长按 AirPods 柄 / 耳机按键唤起 Siri，说"CloudSail" | AirPods、支持 Siri 的耳机 |
| **主屏幕 / 小组件** | 把快捷指令放主屏，点一下 | 任何耳机 |
| **辅助触控 / 背面轻点** | 设置→辅助功能→触控，绑定快捷指令 | 任何耳机，免掏手机 |
| **蓝牙连接自动化** | 快捷指令→自动化→创建→"当蓝牙设备连接"，选你的耳机，运行 CloudSail | 戴上耳机自动启动 |

> 注意：iPhone 若连了眼镜的 WiFi 热点，Mac 的 iPhone 热点链路可能断。**音频走蓝牙，数据走蜂窝/Wi-Fi，别连眼镜热点**，只在导出录音时临时连。

## 四、Android 端（同样思路）

用 **Tasker** 或 **MacroDroid**：
- 事件：蓝牙设备连接 / 耳机按键
- 任务：语音输入（原生 RecognizerIntent）→ HTTP POST `/api/voice/turn` → 朗读（TTS）
- JSON 里读 `speak` 字段念出来

## 五、安全边界

- 只有 `business.task / git.status / tests.run` 三类动作，语音不能生成任意命令。
- 所有写操作必须二次确认（说"确认"）；计划 180 秒过期。
- 令牌若启用（`needsToken:true`），在动作 2 的请求头加 `X-Voice-Token`。
- 确认词表在 `backend/main.py` 的 `_CONFIRM_WORDS`，可按需增删。

## 六、当前状态自查

打开 `http://172.20.10.19:8000/api/agent/config`：
- `serverIp` → 快捷指令里用的地址
- `needsToken` → 动作 2 是否要加令牌头
- `adapter=queue` 表示任务只落文件；要真正触发 云端执行通道，在 `backend/.env` 设 `EXEC_ADAPTER=openapi` 或 `desktop_cli`。
