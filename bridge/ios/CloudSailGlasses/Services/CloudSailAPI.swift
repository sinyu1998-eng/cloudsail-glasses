import Foundation

/// CloudSail 后端 API 客户端。所有密钥只在 Mac 后端，App 只存一个局域网地址。
final class CloudSailAPI {
    static let shared = CloudSailAPI()

    /// 运行后端的 Mac 局域网地址。存 UserDefaults，换网络后在 App 内改，不用重编译。
    static let baseURLKey = "cloudsail.baseURL"
    var baseURL: String {
        get { UserDefaults.standard.string(forKey: Self.baseURLKey) ?? "http://192.168.110.28:8000" }
        set { UserDefaults.standard.set(newValue, forKey: Self.baseURLKey) }
    }

    private var serverBase: String {
        baseURL.hasSuffix("/") ? String(baseURL.dropLast()) : baseURL
    }

    struct TurnResponse: Decodable {
        let speak: String
        let state: String?
        let planId: String?
        let action: String?
        let task: String?
    }

    /// 把听写到的文字送进后端，拿回要朗读的回复。
    func turn(text: String, source: String = "glasses", completion: @escaping (Result<TurnResponse, Error>) -> Void) {
        guard let url = URL(string: baseURL + "/api/voice/turn") else {
            completion(.failure(NSError(domain: "CloudSail", code: -1, userInfo: [NSLocalizedDescriptionKey: "地址无效"])))
            return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["text": text, "source": source])
        URLSession.shared.dataTask(with: req) { data, _, err in
            if let err = err { completion(.failure(err)); return }
            guard let data = data else {
                completion(.failure(NSError(domain: "CloudSail", code: -2, userInfo: nil)))
                return
            }
            do {
                let decoded = try JSONDecoder().decode(TurnResponse.self, from: data)
                completion(.success(decoded))
            } catch {
                completion(.failure(error))
            }
        }.resume()
    }

    /// 三个 copilot 场景：quote / advice / negotiate。数字由后端确定性计算。
    func copilot(scene: String, text: String, completion: @escaping (Result<TurnResponse, Error>) -> Void) {
        guard let url = URL(string: baseURL + "/api/copilot") else {
            completion(.failure(NSError(domain: "CloudSail", code: -1, userInfo: nil)))
            return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["scene": scene, "text": text])
        URLSession.shared.dataTask(with: req) { data, _, err in
            if let err = err { completion(.failure(err)); return }
            guard let data = data else {
                completion(.failure(NSError(domain: "CloudSail", code: -2, userInfo: nil)))
                return
            }
            do {
                let decoded = try JSONDecoder().decode(TurnResponse.self, from: data)
                completion(.success(decoded))
            } catch {
                completion(.failure(error))
            }
        }.resume()
    }

    struct AlertItem: Decodable, Identifiable {
        let id: String
        let severity: String
        let type: String
        let title: String
        let speak: String
        let orderId: String?
    }

    struct AlertsResponse: Decodable {
        let alerts: [AlertItem]
        let count: Int
        let speak: String
    }

    /// 主动告警：轮询订单异常，返回可直接播报的语音。
    func alerts(completion: @escaping (Result<AlertsResponse, Error>) -> Void) {
        guard let url = URL(string: baseURL + "/api/alerts") else {
            completion(.failure(NSError(domain: "CloudSail", code: -1, userInfo: nil)))
            return
        }
        URLSession.shared.dataTask(with: url) { data, _, err in
            if let err = err { completion(.failure(err)); return }
            guard let data = data else {
                completion(.failure(NSError(domain: "CloudSail", code: -2, userInfo: nil)))
                return
            }
            do {
                completion(.success(try JSONDecoder().decode(AlertsResponse.self, from: data)))
            } catch {
                completion(.failure(error))
            }
        }.resume()
    }

    /// 处置一条告警（语音说“处理/跳过”时调用）。
    func ackAlert(id: String, completion: @escaping (Result<AlertsResponse, Error>) -> Void) {
        guard let url = URL(string: baseURL + "/api/alerts/ack") else {
            completion(.failure(NSError(domain: "CloudSail", code: -1, userInfo: nil)))
            return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["id": id])
        URLSession.shared.dataTask(with: req) { data, _, err in
            if let err = err { completion(.failure(err)); return }
            guard let data = data else {
                completion(.failure(NSError(domain: "CloudSail", code: -2, userInfo: nil)))
                return
            }
            // ack 返回 {ok,id,remaining,speak}，再拉一次完整列表保持 UI 一致
            do {
                _ = try JSONDecoder().decode(AlertsResponse.self, from: data)
            } catch {
                // ack 响应结构不同，忽略解析，直接重新拉取
            }
            self.alerts(completion: completion)
        }.resume()
    }

    /// 语音转写：把眼镜导出的 OPUS/WAV 音频文件上传转文字。
    func transcribe(audioURL: URL, completion: @escaping (Result<String, Error>) -> Void) {
        guard let url = URL(string: baseURL + "/api/asr") else {
            completion(.failure(NSError(domain: "CloudSail", code: -1, userInfo: nil)))
            return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let data = (try? Data(contentsOf: audioURL)) ?? Data()
        let b64 = data.base64EncodedString()
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["audioBase64": b64, "lang": "zh"])
        URLSession.shared.dataTask(with: req) { data, _, err in
            if let err = err { completion(.failure(err)); return }
            guard let data = data,
                  let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  let text = obj["text"] as? String else {
                completion(.failure(NSError(domain: "CloudSail", code: -3, userInfo: nil)))
                return
            }
            completion(.success(text))
        }.resume()
    }

    // MARK: - BP 40 秒链路：见（采集）→ 判断（ABC）→ 算（产能）→ 说（三档报价）

    struct Customer: Decodable {
        let customerId: String
        let company: String
        let person: String?
        let title: String?
        let country: String?
        let qty: Int?
        let due: String?
        let level: String
        let levelText: String
        let reasons: [String]?
        let advice: String?
    }

    struct QuoteTiers: Decodable {
        let ideal: Double
        let deal: Double
        let floor: Double
    }

    struct QuoteAdvice: Decodable, Identifiable {
        let quoteId: String
        let name: String
        let qty: Int
        let tiers: QuoteTiers
        let leadDays: Int
        let leadRush: Int
        let status: String?
        var id: String { quoteId }
    }

    struct CaptureResponse: Decodable {
        let ok: Bool
        let customer: Customer
        let brief: [String]
        let quote: QuoteAdvice
        let speak: String
    }

    struct CapacityResponse: Decodable {
        let ok: Bool
        let qty: Int
        let remaining: Int
        let earliestStart: String
        let batchAdvice: String?
        let speak: String
    }

    struct AcceptResponse: Decodable {
        let ok: Bool
        let locked: Bool?
        let speak: String
    }

    private func post<T: Decodable>(_ path: String, body: [String: Any],
                                    completion: @escaping (Result<T, Error>) -> Void) {
        guard let url = URL(string: serverBase + path) else {
            completion(.failure(NSError(domain: "CloudSail", code: -1,
                                        userInfo: [NSLocalizedDescriptionKey: "地址无效"])))
            return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.timeoutInterval = 20
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        URLSession.shared.dataTask(with: req) { data, _, err in
            if let err = err { completion(.failure(err)); return }
            guard let data = data else {
                completion(.failure(NSError(domain: "CloudSail", code: -2, userInfo: nil)))
                return
            }
            do {
                completion(.success(try JSONDecoder().decode(T.self, from: data)))
            } catch {
                completion(.failure(error))
            }
        }.resume()
    }

    /// 见：名片文字 / 口述 → 客户入库 + ABC 判断 + 三档报价。
    func capture(text: String, kind: String = "card",
                 completion: @escaping (Result<CaptureResponse, Error>) -> Void) {
        post("/api/capture",
             body: ["text": text, "kind": kind, "source": "glasses", "device": "iPhone+HFP"],
             completion: completion)
    }

    /// 算：这单接不接得下、会不会撞单、最早何时开工。
    func capacity(qty: Int, sku: String = "",
                  completion: @escaping (Result<CapacityResponse, Error>) -> Void) {
        post("/api/capacity/check", body: ["qty": qty, "sku": sku], completion: completion)
    }

    /// 说：采纳某一档报价并留痕；低于底价会被后端锁定，转老板审批。
    func acceptQuote(quoteId: String, tier: String, price: Double? = nil,
                     completion: @escaping (Result<AcceptResponse, Error>) -> Void) {
        var body: [String: Any] = ["tier": tier]
        if let price = price { body["price"] = price }
        post("/api/quote/advice/\(quoteId)/accept", body: body, completion: completion)
    }
}
