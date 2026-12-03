import SwiftUI

/// HUD 大字模式：眼镜/手机抬眼就能读，最多 4 行。
/// BP 的硬约束——现场只能显示 3–4 行，眼睛不离开客户。
struct HUDView: View {
    let title: String
    let lines: [String]
    var accent: Color = .green

    @Environment(\.dismiss) private var dismiss
    @State private var didSpeak = false

    private var shown: [String] { Array(lines.filter { !$0.isEmpty }.prefix(4)) }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()

            VStack(alignment: .leading, spacing: 20) {
                HStack {
                    Text(title.uppercased())
                        .font(.system(size: 13, weight: .semibold, design: .monospaced))
                        .foregroundColor(accent.opacity(0.8))
                        .tracking(2)
                    Spacer()
                    Button {
                        dismiss()
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 26))
                            .foregroundColor(.white.opacity(0.35))
                    }
                }

                Spacer(minLength: 0)

                ForEach(Array(shown.enumerated()), id: \.offset) { idx, line in
                    Text(line)
                        .font(.system(size: idx == 0 ? 34 : 26,
                                      weight: idx == 0 ? .bold : .semibold,
                                      design: .rounded))
                        .foregroundColor(idx == 0 ? accent : .white)
                        .lineLimit(1)
                        .minimumScaleFactor(0.5)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }

                Spacer(minLength: 0)

                HStack(spacing: 14) {
                    Button {
                        SpeechService.shared.speak(shown.joined(separator: "。"))
                    } label: {
                        Label("重播", systemImage: "speaker.wave.2.fill")
                            .font(.system(size: 17, weight: .semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 14)
                            .background(accent.opacity(0.18))
                            .foregroundColor(accent)
                            .cornerRadius(14)
                    }
                    Button {
                        dismiss()
                    } label: {
                        Label("收起", systemImage: "chevron.down")
                            .font(.system(size: 17, weight: .semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 14)
                            .background(Color.white.opacity(0.08))
                            .foregroundColor(.white)
                            .cornerRadius(14)
                    }
                }
            }
            .padding(.horizontal, 28)
            .padding(.vertical, 24)
        }
        .statusBarHidden(true)
        .onAppear {
            guard !didSpeak else { return }
            didSpeak = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
                SpeechService.shared.speak(shown.joined(separator: "。"))
            }
        }
    }
}
