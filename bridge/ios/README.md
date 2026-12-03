# 云帆眼镜助手 · iOS 原生 App（已编译验证通过）

不通过网页，直接用眼镜交互。选择**最简单最可靠的路径 2：HFP 蓝牙音频 + 系统原生听写**。

## 状态：已验证

- ✅ Xcode 26.3 编译 **BUILD SUCCEEDED**（模拟器 arm64 + x86_64）
- ✅ 已安装到 iPhone 16e 模拟器并成功启动（进程正常）
- ✅ UI 实测：三个场景按钮、听写、发送、中文显示全部正常
- ✅ 后端三个 copilot 场景 + voice/turn 端到端全部返回正确
- ✅ Siri 短语（App Intents）编译通过：云帆报价 / 云帆建议 / 云帆谈判 / 云帆订单提醒
- ✅ 对话式语音反馈：播报 → 追问 → 继续听，声音走蓝牙（allowBluetoothHFP + A2DP）
- ✅ 订单主动告警：每 30 秒轮询，橙色告警卡片 + 语音播报 + 一句话处置（实测显示 5 条告警）

项目文件：`CloudSailGlasses.xcodeproj`（可直接双击用 Xcode 打开）

## 一、为什么选路径 2（HFP）而不是路径 1（SDK 录音导出）

| 对比 | 路径 1 · SDK 录音导出 | 路径 2 · HFP 原生听写 ✅ |
|---|---|---|
| 实时性 | 数秒延迟（录音→WiFi导出→转写） | 实时 |
| 依赖 | 第三方逆向 SDK + 语音转写 + API Key | 只需系统框架，无需 Key |
| 稳定性 | 固件升级可能失效 | 系统级，稳定 |
| 复杂度 | 高（BLE + WiFi 热点 + 文件下载） | 低（SFSpeechRecognizer） |

结论：眼镜既然已经作为蓝牙音频设备连上 iPhone（你已验证路线 A），直接用系统听写就是最短路径。**路径 1 的代码保留在 `GlassesBridge.swift`，作为将来固件定制时的备选，当前不用。**

## 二、关于 "Hey Glasses"（必须接受的边界）

"Hey Glasses" 唤醒的是**眼镜固件内的厂商助手**，第三方 SDK 拿不到这个唤醒事件，也拿不到实时音频流。所以不能让这句词直接触发 CloudSail。

当前方案：眼镜作为蓝牙耳机，交互有三条入口——
1. **Siri 短语**：喊"嘿 Siri，云帆报价 保温杯2000件"直达（无需打开 App，见 `CloudSailShortcuts.swift`）
2. **App 听写按钮**：点一下开始听
3. **连续对话**：播报完自动追问并继续听（开关可关）

三个场景的语音内容走系统麦克风 → CloudSail → 系统 TTS 从眼镜播出。
首次使用需在"设置 → 辅助功能 → 触控 → 背面轻点"或长按镜腿唤 Siri 绑定到快捷短语，免掏手机。

> 注：App Intents 短语必须含应用名，项目显示名设为"云帆"，因此喊"云帆报价"即可命中。Siri 首次需要在系统中录入短语（设置 → Siri → 快捷指令）。

要真正做到"喊一句就触发"，需在**定制眼镜固件时把唤醒事件上报 + 实时音频流写进规格**——这是长期方案，不是样机能解决的。

## 三、真机运行步骤（需要你操作，我无法代劳签名）

1. **打开项目**：双击 `CloudSailGlasses.xcodeproj`
2. **选设备**：Xcode 顶部设备栏选你的 iPhone（数据线连上）
3. **签名**：Signing & Capabilities → Team 选你的 Apple ID（免费个人账号即可，7 天有效）
4. **改地址**：`Services/CloudSailAPI.swift` 里 `baseURL` 确认是 `http://172.20.10.19:8000`（换网络后更新）
5. **Run**（⌘R）：装到手机，首次会请求麦克风和语音识别权限，点允许
6. **连眼镜**：iPhone 设置 → 蓝牙 → 眼镜作为音频设备连接；控制中心选它为音频输出
7. **测试**：打开 App → 选场景 → 点"听写"说话 → 点"发送到 CloudSail" → 听播报

## 四、三个场景怎么用

| 场景 | 说什么 | 后端行为 |
|---|---|---|
| 报价 | "保温杯 2000 件发给客户" | 从 products/orders 取数，确定性公式算价，可审计 |
| 知识库建议 | "我在看保温杯，给点建议" | 基于现有产品/订单给建议（接你的知识库后可扩展） |
| 谈判 copilot | "客户压价，怎么谈" | 给话术和让价边界，低于底价需审批 |

## 五、代码结构

```
bridge/ios/
├── CloudSailGlasses.xcodeproj/        # 可编译的 Xcode 项目
└── CloudSailGlasses/
    ├── CloudSailGlassesApp.swift      # @main 入口
    ├── Info.plist                     # 麦克风/语音识别权限 + 允许局域网 HTTP
    ├── Views/ContentView.swift        # 主界面：场景 + 听写 + 发送
    └── Services/
        ├── CloudSailAPI.swift         # 后端 API（turn + asr + copilot）
        ├── SpeechService.swift        # 系统 TTS 播报
        ├── Scenarios.swift            # 三场景提示词
        └── GlassesBridge.swift        # SDK 桥接协议（路径1备选，当前不用）
```

## 六、已知边界

- "Hey Glasses" 固件助手不能直接替换——厂商没开放接口
- 眼镜连 App（BLE 拍照）和连系统蓝牙（HFP 音频）通常不能同时用
- 真机签名需要你的 Apple ID，我无法代劳
- 默认执行通道把任务落入本地队列；需要接外部执行器时，在 `.env` 配置 `CS_EXEC_ADAPTER` 及对应的 `CS_EXEC_*` 项（见 `backend/.env.example`），整套通道是可插拔的

## 七、商业判断

用这个 App 快速验证"报价/建议/copilot"三个场景的真实价值。真正的护城河不是在这副样机上 hack 唤醒词，而是把"唤醒事件上报 + 实时音频 + 双角色共存"写进定制眼镜规格，再把这套协议做成 SDK 卖给厂商——卖铲子，不淘金。
