import AppIntents
import Foundation

// MARK: - Siri / 语音快捷指令入口
// 用户可直接说：“嘿 Siri，云帆报价 保温杯2000件”
// Siri 会把后面的话作为 utterance 传进来，App 在前台/后台都能完成请求，
// 结果由 Siri 用系统语音播报（走当前蓝牙音频路由），无需打开 App 点按钮。

struct CloudSailShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: CloudSailQuoteIntent(),
            phrases: ["\(.applicationName)报价", "用\(.applicationName)报价", "\(.applicationName)报价 \(.applicationName)"],
            shortTitle: "云帆报价",
            systemImageName: "doc.text"
        )
        AppShortcut(
            intent: CloudSailAdviceIntent(),
            phrases: ["\(.applicationName)建议", "\(.applicationName)现场建议"],
            shortTitle: "云帆建议",
            systemImageName: "book"
        )
        AppShortcut(
            intent: CloudSailNegotiateIntent(),
            phrases: ["\(.applicationName)谈判", "\(.applicationName)谈判助手"],
            shortTitle: "云帆谈判",
            systemImageName: "bubble.left.and.bubble.right"
        )
        AppShortcut(
            intent: CloudSailAlertsIntent(),
            phrases: ["\(.applicationName)订单提醒", "\(.applicationName)查订单"],
            shortTitle: "订单提醒",
            systemImageName: "bell.badge"
        )
    }
}

// MARK: - 公共异步封装
private func cloudSpeak(scene: String, utterance: String) async -> String {
    await withCheckedContinuation { cont in
        CloudSailAPI.shared.copilot(scene: scene, text: utterance) { result in
            switch result {
            case .success(let r): cont.resume(returning: r.speak)
            case .failure: cont.resume(returning: "请求失败，请检查网络或后端地址")
            }
        }
    }
}

// MARK: - 报价
struct CloudSailQuoteIntent: AppIntent {
    static var title: LocalizedStringResource = "云帆报价"
    static var description = IntentDescription("根据产品成本与订单数量，给出可审计的报价")

    @Parameter(title: "需求")
    var utterance: String

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let text = utterance.isEmpty ? "保温杯1000件报价" : utterance
        let speak = await cloudSpeak(scene: "quote", utterance: text)
        return .result(dialog: IntentDialog(stringLiteral: speak))
    }
}

// MARK: - 现场建议
struct CloudSailAdviceIntent: AppIntent {
    static var title: LocalizedStringResource = "云帆建议"
    static var description = IntentDescription("基于知识库与最近订单，给出现场建议")

    @Parameter(title: "需求")
    var utterance: String

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let text = utterance.isEmpty ? "给我现场建议" : utterance
        let speak = await cloudSpeak(scene: "advice", utterance: text)
        return .result(dialog: IntentDialog(stringLiteral: speak))
    }
}

// MARK: - 谈判 copilot
struct CloudSailNegotiateIntent: AppIntent {
    static var title: LocalizedStringResource = "云帆谈判"
    static var description = IntentDescription("给出谈判话术与让价边界")

    @Parameter(title: "需求")
    var utterance: String

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let text = utterance.isEmpty ? "客户压价怎么谈" : utterance
        let speak = await cloudSpeak(scene: "negotiate", utterance: text)
        return .result(dialog: IntentDialog(stringLiteral: speak))
    }
}

// MARK: - 订单告警播报
struct CloudSailAlertsIntent: AppIntent {
    static var title: LocalizedStringResource = "订单提醒"
    static var description = IntentDescription("播报当前订单异常与待处置事项")

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let speak: String = await withCheckedContinuation { cont in
            CloudSailAPI.shared.alerts { result in
                switch result {
                case .success(let r): cont.resume(returning: r.speak)
                case .failure: cont.resume(returning: "暂时读不到订单数据")
                }
            }
        }
        return .result(dialog: IntentDialog(stringLiteral: speak))
    }
}
