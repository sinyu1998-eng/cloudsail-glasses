import SwiftUI
import PhotosUI
import UIKit

/// 见 → 判断 → 算 → 说：名片/口述采集，后端返回 ABC 分级、三档报价、产能结论。
/// 眼镜端只做采集与显示，判断与数字全在 CloudSail 后端，保证可审计。
struct CaptureView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var rawText: String
    @State private var pickerItem: PhotosPickerItem?
    @State private var isBusy = false
    @State private var result: CloudSailAPI.CaptureResponse?
    @State private var capacity: CloudSailAPI.CapacityResponse?
    @State private var feedback = ""
    @State private var errorText = ""
    @State private var showHUD = false

    private let api = CloudSailAPI.shared

    init(initialText: String = "") {
        _rawText = State(initialValue: initialText)
    }

    var body: some View {
        NavigationView {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    inputCard
                    actionRow
                    if !errorText.isEmpty {
                        Text(errorText).font(.caption).foregroundColor(.red)
                    }
                    if let r = result {
                        resultCard(r)
                    }
                    Text("名片只识别文字，不做人脸识别；图片不上传，只传识别后的文字。")
                        .font(.caption2).foregroundColor(.secondary)
                }
                .padding(16)
            }
            .navigationTitle("现场采集")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button("关闭") { dismiss() }
                }
            }
            .fullScreenCover(isPresented: $showHUD) {
                if let r = result {
                    HUDView(title: "CloudSail · 现场判断",
                            lines: hudLines(r),
                            accent: levelColor(r.customer.level))
                }
            }
        }
        .onChange(of: pickerItem) { newItem in
            guard let newItem = newItem else { return }
            Task {
                guard let data = try? await newItem.loadTransferable(type: Data.self),
                      let image = UIImage(data: data) else { return }
                OcrService.recognize(image: image) { text in
                    if text.isEmpty {
                        errorText = "没识别到文字，换一张更清晰的名片试试"
                    } else {
                        rawText = text
                        errorText = ""
                    }
                }
            }
        }
    }

    // MARK: - 输入

    private var inputCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("名片文字 / 现场口述").font(.headline)
            TextEditor(text: $rawText)
                .frame(minHeight: 110)
                .padding(8)
                .background(Color.gray.opacity(0.1))
                .cornerRadius(10)
                .overlay(
                    Group {
                        if rawText.isEmpty {
                            Text("例：拜访华信贸易，找王总，德国客户，采购经理，保温杯两千件，7月交货")
                                .font(.footnote).foregroundColor(.secondary)
                                .padding(16)
                                .allowsHitTesting(false)
                        }
                    }, alignment: .topLeading
                )
            PhotosPicker(selection: $pickerItem, matching: .images) {
                Label("拍名片？从相册识别", systemImage: "text.viewfinder")
                    .font(.subheadline)
            }
        }
        .padding(12)
        .background(Color.blue.opacity(0.06))
        .cornerRadius(12)
    }

    private var actionRow: some View {
        HStack(spacing: 12) {
            Button {
                submit()
            } label: {
                Label(isBusy ? "判断中…" : "采集并判断", systemImage: "sparkle.magnifyingglass")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .disabled(isBusy || rawText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

            Button {
                checkCapacity()
            } label: {
                Label("查产能", systemImage: "gauge.with.dots.needle.67percent")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .disabled(isBusy)
        }
    }

    // MARK: - 结果

    private func resultCard(_ r: CloudSailAPI.CaptureResponse) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .firstTextBaseline) {
                Text(r.customer.company).font(.title3).bold()
                Text(r.customer.levelText)
                    .font(.caption).bold()
                    .padding(.horizontal, 8).padding(.vertical, 3)
                    .background(levelColor(r.customer.level).opacity(0.15))
                    .foregroundColor(levelColor(r.customer.level))
                    .cornerRadius(8)
                Spacer()
            }
            if let sub = subtitle(r.customer) {
                Text(sub).font(.caption).foregroundColor(.secondary)
            }

            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(r.brief.enumerated()), id: \.offset) { _, line in
                    HStack(alignment: .top, spacing: 6) {
                        Text("·").foregroundColor(.secondary)
                        Text(line).font(.subheadline)
                    }
                }
            }

            Divider()

            Text("三档报价 · 可回放").font(.headline)
            HStack(spacing: 8) {
                tierCard("理想价", r.quote.tiers.ideal, .blue, r.quote)
                tierCard("成交价", r.quote.tiers.deal, .green, r.quote)
                tierCard("底价", r.quote.tiers.floor, .orange, r.quote)
            }
            Text("标准交期 \(r.quote.leadDays) 天 · 加急 \(r.quote.leadRush) 天（+4%）· 报价单 \(r.quote.quoteId)")
                .font(.caption2).foregroundColor(.secondary)

            if let c = capacity {
                Divider()
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: c.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .foregroundColor(c.ok ? .green : .orange)
                    Text(c.speak).font(.footnote)
                }
            }

            if !feedback.isEmpty {
                Text(feedback).font(.footnote).foregroundColor(.green)
            }

            Button {
                showHUD = true
            } label: {
                Label("HUD 大字显示", systemImage: "eyeglasses")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .tint(.black)
        }
        .padding(14)
        .background(Color.gray.opacity(0.08))
        .cornerRadius(14)
    }

    private func tierCard(_ label: String, _ price: Double, _ color: Color,
                          _ quote: CloudSailAPI.QuoteAdvice) -> some View {
        VStack(spacing: 6) {
            Text(label).font(.caption2).foregroundColor(color)
            Text(String(format: "%.2f", price))
                .font(.system(size: 20, weight: .bold, design: .rounded))
            Button("采纳") {
                accept(quote: quote, tier: label == "理想价" ? "ideal" : (label == "成交价" ? "deal" : "floor"),
                       price: price)
            }
            .font(.caption2)
            .buttonStyle(.bordered)
            .tint(color)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 10)
        .background(color.opacity(0.08))
        .cornerRadius(10)
    }

    // MARK: - 动作

    private func submit() {
        let text = rawText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        isBusy = true
        errorText = ""
        feedback = ""
        capacity = nil
        api.capture(text: text) { res in
            DispatchQueue.main.async {
                isBusy = false
                switch res {
                case .success(let r):
                    result = r
                    SpeechService.shared.speak(r.speak)
                    api.capacity(qty: r.quote.qty) { cres in
                        DispatchQueue.main.async {
                            if case .success(let c) = cres { capacity = c }
                        }
                    }
                case .failure(let e):
                    errorText = "后端没响应：\(e.localizedDescription)"
                }
            }
        }
    }

    private func checkCapacity() {
        let qty = result?.quote.qty ?? 1000
        api.capacity(qty: qty) { res in
            DispatchQueue.main.async {
                switch res {
                case .success(let c): capacity = c; SpeechService.shared.speak(c.speak)
                case .failure(let e): errorText = "产能查询失败：\(e.localizedDescription)"
                }
            }
        }
    }

    private func accept(quote: CloudSailAPI.QuoteAdvice, tier: String, price: Double) {
        api.acceptQuote(quoteId: quote.quoteId, tier: tier, price: price) { res in
            DispatchQueue.main.async {
                switch res {
                case .success(let r):
                    feedback = r.speak
                    SpeechService.shared.speak(r.speak)
                case .failure(let e):
                    errorText = "采纳失败：\(e.localizedDescription)"
                }
            }
        }
    }

    // MARK: - 展示辅助

    private func subtitle(_ c: CloudSailAPI.Customer) -> String? {
        var parts: [String] = []
        if let p = c.person, !p.isEmpty { parts.append(p) }
        if let t = c.title, !t.isEmpty { parts.append(t) }
        if let country = c.country, !country.isEmpty { parts.append(country) }
        if let q = c.qty, q > 0 { parts.append("\(q) 件") }
        if let d = c.due, !d.isEmpty { parts.append(d) }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private func levelColor(_ level: String) -> Color {
        switch level {
        case "A": return .green
        case "B": return .orange
        default: return .red
        }
    }

    private func hudLines(_ r: CloudSailAPI.CaptureResponse) -> [String] {
        [
            r.customer.levelText,
            "\(r.customer.company) · \(r.customer.qty ?? r.quote.qty) 件",
            "理想\(String(format: "%.1f", r.quote.tiers.ideal))｜成交\(String(format: "%.1f", r.quote.tiers.deal))｜底价\(String(format: "%.1f", r.quote.tiers.floor))",
            capacity?.ok == false ? "产能不够：\(capacity?.earliestStart ?? "需拆单")" : "交期 \(r.quote.leadDays) 天 · 加急 \(r.quote.leadRush) 天",
        ]
    }
}

/// 后端地址设置：换 Wi-Fi / 换 Mac 后直接改，不用重新编译。
struct ServerSettingsView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var address = CloudSailAPI.shared.baseURL

    var body: some View {
        NavigationView {
            Form {
                Section(header: Text("CloudSail 后端地址")) {
                    TextField("http://192.168.1.10:8000", text: $address)
                        .keyboardType(.URL)
                        .autocapitalization(.none)
                        .disableAutocorrection(true)
                }
                Section(footer: Text("手机和运行后端的 Mac 需在同一 Wi-Fi。启动后端：cd backend && uvicorn main:app --host 0.0.0.0 --port 8000")) {
                    Button("保存") {
                        var value = address.trimmingCharacters(in: .whitespacesAndNewlines)
                        if !value.hasPrefix("http") { value = "http://" + value }
                        CloudSailAPI.shared.baseURL = value
                        dismiss()
                    }
                }
            }
            .navigationTitle("设置")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("取消") { dismiss() }
                }
            }
        }
    }
}
