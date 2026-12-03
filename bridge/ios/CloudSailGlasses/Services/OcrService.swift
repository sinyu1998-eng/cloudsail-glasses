import Foundation
import UIKit
import Vision

/// 端侧名片 / 门头 OCR：只识别文字，不做人脸识别，符合 BP 的「只认物不认人」。
/// 识别结果交给后端 /api/capture 做字段抽取与 ABC 判断，原始图片不上传。
enum OcrService {
    static func recognize(image: UIImage, completion: @escaping (String) -> Void) {
        guard let cgImage = image.cgImage else {
            completion("")
            return
        }
        let request = VNRecognizeTextRequest { req, _ in
            let observations = req.results as? [VNRecognizedTextObservation] ?? []
            let lines = observations.compactMap { $0.topCandidates(1).first?.string }
            DispatchQueue.main.async { completion(lines.joined(separator: "\n")) }
        }
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = true
        request.recognitionLanguages = ["zh-Hans", "en-US"]
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                try VNImageRequestHandler(cgImage: cgImage, options: [:]).perform([request])
            } catch {
                DispatchQueue.main.async { completion("") }
            }
        }
    }
}
