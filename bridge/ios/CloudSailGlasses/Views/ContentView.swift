import SwiftUI
import Speech

/// 云帆眼镜助手主界面。眼镜负责麦克风/扬声器，App 负责听写、转发与语音反馈。
/// 三条能力：1) 场景 copilot  2) 对话式追问  3) 订单异常主动提醒 + 语音处置
struct ContentView: View {
    @State private var selectedScenario: Scenario = .quote
    @State private var transcript = ""
    @State private var reply = ""
    @State private var isListening = false
    @State private var deviceStatus = "未连接眼镜"
    @State private var showAlert = false
    @State private var alertText = ""
    @State private var continuous = true
    @State private var alerts: [CloudSailAPI.AlertItem] = []
    @State private var knownAlertIds = Set<String>()
    @State private var timer = Timer.publish(every: 30, on: .main, in: .common).autoconnect()
    @State private var activeSheet: ActiveSheet?
    @State private var showReplyHUD = false

    private enum ActiveSheet: String, Identifiable {
        case capture, settings
        var id: String { rawValue }
    }

    private let speech = SpeechService.shared
    private let api = CloudSailAPI.shared

    var body: some View {
        NavigationView {
            VStack(spacing: 16) {
                // 设备状态
                HStack {
                    Circle().fill(deviceStatus.contains("已连接") ? .green : .gray).frame(width: 10, height: 10)
                    Text(deviceStatus).font(.subheadline)
                    Spacer()
                    Toggle("连续对话", isOn: $continuous).labelsHidden()
                    Text("连续对话").font(.caption)
                }
                .padding(.horizontal)

                // 主动告警卡片
                if !alerts.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Label("订单提醒 · \(alerts.count)", systemImage: "bell.badge.fill")
                                .font(.headline).foregroundColor(.orange)
                            Spacer()
                            Button("全部播报") { speech.speak(alertSummary()) }
                                .font(.caption)
                        }
                        ForEach(alerts.prefix(3)) { a in
                            HStack(alignment: .top) {
                                Image(systemName: a.severity == "high" ? "exclamationmark.triangle.fill" : "exclamationmark.circle")
                                    .foregroundColor(a.severity == "high" ? .red : .orange)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(a.title).font(.subheadline).bold()
                                    Text(a.speak).font(.caption).foregroundColor(.secondary)
                                }
                                Spacer()
                                Button("处理") { ack(a) }
                                    .font(.caption)
                            }
                        }
                    }
                    .padding(12)
                    .background(Color.orange.opacity(0.08))
                    .cornerRadius(12)
                    .padding(.horizontal)
                }

                // 场景选择
                VStack(alignment: .leading, spacing: 8) {
                    Text("选择场景").font(.headline)
                    HStack(spacing: 8) {
                        ForEach(Scenario.allCases) { s in
                            Button {
                                selectedScenario = s
                            } label: {
                                VStack {
                                    Image(systemName: s.icon)
                                    Text(s.rawValue).font(.caption)
                                }
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 10)
                                .background(selectedScenario == s ? Color.blue.opacity(0.2) : Color.gray.opacity(0.1))
                                .cornerRadius(10)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                .padding(.horizontal)

                // 听写文本
                VStack(alignment: .leading, spacing: 8) {
                    Text("说出你的需求（或喊 Siri：云帆报价）").font(.headline)
                    TextEditor(text: $transcript)
                        .frame(height: 80)
                        .padding(8)
                        .background(Color.gray.opacity(0.1))
                        .cornerRadius(10)
                }
                .padding(.horizontal)

                // 操作按钮
                HStack(spacing: 12) {
                    Button {
                        startListening()
                    } label: {
                        Label(isListening ? "聆听中…" : "听写", systemImage: "mic.circle.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(isListening)

                    Button {
                        sendToCloudSail()
                    } label: {
                        Label("发送", systemImage: "paperplane.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .disabled(transcript.isEmpty)
                }
                .padding(.horizontal)

                // 回复
                if !reply.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("CloudSail 回复").font(.headline)
                        Text(reply).font(.body).padding()
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Color.blue.opacity(0.1))
                            .cornerRadius(10)
                        HStack(spacing: 16) {
                            Button("重播") { speech.speak(reply) }
                                .font(.caption)
                            Button("HUD 大字") { showReplyHUD = true }
                                .font(.caption)
                        }
                    }
                    .padding(.horizontal)
                }

                Spacer()
            }
            .navigationTitle("云帆眼镜助手")
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button {
                        activeSheet = .settings
                    } label: {
                        Image(systemName: "gearshape")
                    }
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button {
                        activeSheet = .capture
                    } label: {
                        Label("采集", systemImage: "person.text.rectangle")
                    }
                }
            }
            .sheet(item: $activeSheet) { sheet in
                switch sheet {
                case .capture:
                    CaptureView(initialText: transcript)
                case .settings:
                    ServerSettingsView()
                }
            }
            .fullScreenCover(isPresented: $showReplyHUD) {
                HUDView(title: "CloudSail 回复", lines: replyLines, accent: .green)
            }
            .onAppear {
                // 权限改为用户点“听写”时再请求，避免一启动就弹窗打断告警查看
                checkAlerts()
            }
            .onReceive(timer) { _ in checkAlerts() }
            .alert(isPresented: $showAlert) {
                Alert(title: Text("提示"), message: Text(alertText), dismissButton: .default(Text("好")))
            }
        }
    }

    // MARK: - 主动告警：轮询 + 语音提醒
    private func checkAlerts() {
        api.alerts { result in
            guard case .success(let resp) = result else { return }
            DispatchQueue.main.async {
                let ids = Set(resp.alerts.map { $0.id })
                let fresh = ids.subtracting(self.knownAlertIds)
                self.alerts = resp.alerts
                self.knownAlertIds = ids
                // 只在有新告警、且当前没在听写时播报；告警是被动提醒，不抢麦克风
                if !fresh.isEmpty && !self.isListening {
                    self.speakThenListen(resp.speak, autoListen: false)
                }
            }
        }
    }

    private func alertSummary() -> String {
        alerts.isEmpty ? "当前没有订单异常" : "有\(alerts.count)条订单提醒。" + alerts.first!.speak
    }

    private func ack(_ a: CloudSailAPI.AlertItem) {
        api.ackAlert(id: a.id) { _ in
            DispatchQueue.main.async {
                self.knownAlertIds.remove(a.id)
                self.speakThenListen("已处理：" + a.title, autoListen: false)
                self.checkAlerts()
            }
        }
    }

    // MARK: - 对话式语音反馈：播报 → 追问 → 继续听
    private func speakThenListen(_ text: String, autoListen: Bool = true) {
        speech.speak(text) {
            guard autoListen && self.continuous else { return }
            DispatchQueue.main.async {
                self.speech.speak("说下一条跳过，或直接说你的指令") {
                    DispatchQueue.main.async { self.startListening() }
                }
            }
        }
    }

    // MARK: - 听写（眼镜麦克风经 HFP 进来）
    private func startListening() {
        guard !isListening else { return }
        guard SFSpeechRecognizer.authorizationStatus() == .authorized else {
            SFSpeechRecognizer.requestAuthorization { status in
                DispatchQueue.main.async {
                    alertText = "需要授权语音识别：\(status.rawValue)"
                    showAlert = true
                }
            }
            return
        }
        // 先拿麦克风权限：没有授权时 inputNode 格式无效，直接装 tap 会崩溃
        AVAudioSession.sharedInstance().requestRecordPermission { granted in
            DispatchQueue.main.async {
                guard granted else {
                    alertText = "需要麦克风权限：设置 → 云帆 → 麦克风"
                    showAlert = true
                    return
                }
                beginDictation()
            }
        }
    }

    private func beginDictation() {
        guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "zh-CN")) else {
            alertText = "中文语音识别不可用"; showAlert = true; return
        }
        let session = AVAudioSession.sharedInstance()
        do {
            // playAndRecord：蓝牙眼镜（HFP）既能收音也能放回复；录音时压低其他声音
            try session.setCategory(.playAndRecord, mode: .measurement,
                                    options: [.allowBluetoothHFP, .allowBluetoothA2DP, .defaultToSpeaker, .duckOthers])
            try session.setActive(true, options: .notifyOthersOnDeactivation)
        } catch {
            alertText = "音频会话启动失败：\(error.localizedDescription)"
            showAlert = true
            return
        }
        let request = SFSpeechAudioBufferRecognitionRequest()
        let engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        // 会话激活后格式仍可能无效（设备被占用等），兜底防崩
        guard format.sampleRate > 0, format.channelCount > 0 else {
            alertText = "麦克风暂不可用（可能被其他应用占用）"
            showAlert = true
            return
        }
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            request.append(buffer)
        }
        do {
            try engine.start()
            isListening = true
            recognizer.recognitionTask(with: request) { result, error in
                if let result = result {
                    DispatchQueue.main.async { self.transcript = result.bestTranscription.formattedString }
                }
                if error != nil || result?.isFinal == true {
                    engine.stop()
                    input.removeTap(onBus: 0)
                    DispatchQueue.main.async { self.isListening = false }
                }
            }
        } catch {
            alertText = "麦克风启动失败：\(error.localizedDescription)"
            showAlert = true
        }
    }

    private func sendToCloudSail() {
        let text = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let low = text.lowercased()

        // 语音处置告警：说“下一条/跳过/处理提醒”
        if let first = alerts.first,
           low.contains("下一条") || low.contains("跳过") || low.contains("处理提醒") {
            transcript = ""
            ack(first)
            return
        }

        api.copilot(scene: selectedScenario.sceneKey, text: text) { result in
            DispatchQueue.main.async {
                switch result {
                case .success(let resp):
                    self.reply = resp.speak
                    self.transcript = ""
                    self.speakThenListen(resp.speak)
                case .failure(let err):
                    self.alertText = "请求失败：\(err.localizedDescription)"
                    self.showAlert = true
                }
            }
        }
    }

    /// 把回复切成 3–4 行，符合眼镜 HUD 的显示上限。
    private var replyLines: [String] {
        let parts = reply
            .split(whereSeparator: { "。；;\n".contains($0) })
            .map { String($0).trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
        return parts.isEmpty ? [reply] : Array(parts.prefix(4))
    }
}

struct ContentView_Previews: PreviewProvider {
    static var previews: some View { ContentView() }
}
