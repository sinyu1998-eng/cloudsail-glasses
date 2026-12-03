# 通用 AI 眼镜桥接（非 Rokid）

照片里这副眼镜属于通用蓝牙 AI 眼镜，通常没有独立的 Ink 小程序运行时。做法是：眼镜做麦克风/扬声器，手机 App 做 ASR 和 HTTP 转发。

## 文件

- `VoiceBridgeActivity.kt`：最小 Activity，系统 `SpeechRecognizer` 收音转文字，POST 到后端。
- `activity_voice_bridge.xml`：极简界面（说话 / 确认执行）。

## 接入步骤

1. 新建 Android 项目，依赖 `androidx.appcompat:appcompat`，把两个文件放到对应目录。
2. `AndroidManifest.xml` 声明 `RECORD_AUDIO`、`INTERNET` 权限。
3. 把 `VoiceBridgeActivity.kt` 里的 `apiBase` 改成运行后端的电脑 IP；若后端设置了 `VOICE_API_TOKEN`，同步填 `voiceToken`。
4. 眼镜通过蓝牙连接到手机，声音走手机；按界面按钮或眼镜按键映射触发 `planButton`。
5. 流程：`说话 → /api/agent/plan → 屏幕显示确认语 → 点确认执行 → /api/agent/execute`。

## 注意

- 只把**文字**发给后端，不上传原始音频；符合 AGENTS.md 的隐私边界。
- 该骨架只演示协议，生产环境请加：登录鉴权、按钮防重复点击、语音确认、错误重试、后台服务保活。
- 如果眼镜厂商提供 SDK 能直接拿到 PCM，可把系统 ASR 换成任意云端 ASR， POST 格式不变。
