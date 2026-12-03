import Foundation

/// 三个现场 copilot 场景。用户说“Hey Glasses”后说需求，App 听写后加场景前缀送进后端。
enum Scenario: String, CaseIterable, Identifiable {
    case quote = "报价"
    case knowledge = "知识库建议"
    case negotiation = "谈判 copilot"

    var id: String { rawValue }

    /// 把口语映射成发给后端的任务前缀，由云帆商业语言引擎解析为对应动作。
    func prompt(for text: String) -> String {
        switch self {
        case .quote:
            return "报价任务：\(text)。请从订单和产品价格表取数，生成报价单并发给对应客户，先给我确认。"
        case .knowledge:
            return "现场建议：\(text)。请检索现有知识库和最近订单，结合我眼前的产品给出 3 条具体建议。"
        case .negotiation:
            return "谈判 copilot：\(text)。请根据客户历史、底价和交期，实时给我话术和让价边界建议，简短播报。"
        }
    }

    var icon: String {
        switch self {
        case .quote: return "doc.text"
        case .knowledge: return "book"
        case .negotiation: return "bubble.left.and.bubble.right"
        }
    }

    /// 对应后端 /api/copilot 的 scene 参数
    var sceneKey: String {
        switch self {
        case .quote: return "quote"
        case .knowledge: return "advice"
        case .negotiation: return "negotiate"
        }
    }
}
