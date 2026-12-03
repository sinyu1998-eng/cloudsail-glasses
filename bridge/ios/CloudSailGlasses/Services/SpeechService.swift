import Foundation
import AVFoundation

/// 系统 TTS 播报。开启蓝牙路由选项，确保声音从眼镜/耳机出来，而不是手机扬声器。
/// 播完会回调 completion，用来接“追问 + 继续听写”，形成对话式反馈而非一次性提示音。
final class SpeechService: NSObject, AVSpeechSynthesizerDelegate {
    static let shared = SpeechService()
    private let synth = AVSpeechSynthesizer()
    private var onFinish: (() -> Void)?

    override init() {
        super.init()
        synth.delegate = self
    }

    func speak(_ text: String, completion: (() -> Void)? = nil) {
        guard !text.isEmpty else { completion?(); return }
        let session = AVAudioSession.sharedInstance()
        // allowBluetooth(HFP) + allowBluetoothA2DP：两类蓝牙音频设备都能接管
        try? session.setCategory(.playback, mode: .default,
                                 options: [.allowBluetoothHFP, .allowBluetoothA2DP, .duckOthers])
        try? session.setActive(true)
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        onFinish = completion
        let u = AVSpeechUtterance(string: text)
        u.voice = AVSpeechSynthesisVoice(language: "zh-CN")
            ?? AVSpeechSynthesisVoice(language: "zh-Hans")
        u.rate = AVSpeechUtteranceDefaultSpeechRate * 0.95
        synth.speak(u)
    }

    func stop() {
        let cb = onFinish
        onFinish = nil
        synth.stopSpeaking(at: .immediate)
        cb?()
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        let cb = onFinish
        onFinish = nil
        cb?()
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        let cb = onFinish
        onFinish = nil
        cb?()
    }
}
