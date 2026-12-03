import Foundation
import AVFoundation

/// 眼镜 BLE 桥接协议。用第三方 HeyCyan SDK 实现此协议，把眼镜的录音导出给 CloudSail。
///
/// 能力边界（逆向 SDK 已确认）：
/// - 支持：扫描/连接、拍照、录像、录音（开始/停止）、电量、AI 生图、WiFi 导出文件
/// - 不支持：语音唤醒事件回调（"Hey Glasses" 是固件内闭环）、实时音频流
///
/// 因此交互模式是：用户说"Hey Glasses"唤醒固件助手说完需求 → 我们command眼镜录音 →
/// WiFi 导出 OPUS → 转写 → 送进 CloudSail → TTS 播报。
protocol GlassesBridgeDelegate: AnyObject {
    func glassesDidConnect(name: String, battery: Int)
    func glassesDidDisconnect()
    func glassesDidExportAudio(_ url: URL)
}

protocol GlassesBridging {
    var delegate: GlassesBridgeDelegate? { get set }
    func scan()
    func connect(identifier: String)
    func startRecording()
    func stopRecording()
    func exportLatestAudio(completion: @escaping (URL?) -> Void)
}

/// 占位实现：接入时把方法体替换为 QCSDK / QCSDKCmdCreator 调用。
/// 参考：https://github.com/ebowwa/HeyCyanSmartGlassesSDK
final class GlassesBridge: NSObject, GlassesBridging {
    weak var delegate: GlassesBridgeDelegate?

    func scan() {
        // [[QCCentralManager shared] scan]
        // 在 didDiscover 回调里收集 peripheral.identifier.uuidString 与 name
    }

    func connect(identifier: String) {
        // [[QCCentralManager shared] connect:peripheral]
        // 连接后用 QCSDKCmdCreator getDeviceBattery 取电量
        // delegate?.glassesDidConnect(name: name, battery: battery)
    }

    func startRecording() {
        // [QCSDKCmdCreator setDeviceMode:QCOperatorDeviceModeAudio success:... fail:...]
    }

    func stopRecording() {
        // [QCSDKCmdCreator setDeviceMode:QCOperatorDeviceModeAudioStop success:... fail:...]
    }

    func exportLatestAudio(completion: @escaping (URL?) -> Void) {
        // 1. [QCSDKCmdCreator openWifiWithMode:QCOperatorDeviceModeTransfer ...] 拿 ssid/password
        // 2. NEHotspotConfiguration 连眼镜热点，拿 deviceIP
        // 3. GET http://<deviceIP>/manifest.json  → files[] 里找最新 .opus/.wav
        // 4. GET http://<deviceIP>/files/<filename> 下载到本地
        // 5. completion(localURL); delegate?.glassesDidExportAudio(localURL)
        completion(nil)
    }
}
