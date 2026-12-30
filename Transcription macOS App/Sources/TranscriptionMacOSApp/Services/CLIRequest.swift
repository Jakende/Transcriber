import Foundation

/// A short-lived mailbox inside the user's application support folder.
/// Only enumerated GUI actions are supported. No executable or destination path comes from requests.
struct CLIRequest: Decodable {
    let token: UUID
    let action: String
    let id: String
    let expires: Double

    private static let folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Transcription macOS/CLI/Bridge", isDirectory: true)

    static func poll(_ perform: (CLIRequest) -> [String: Any]) {
        let request = folder.appendingPathComponent("request.json")
        guard FileManager.default.fileExists(atPath: request.path),
              let data = try? Data(contentsOf: request),
              let command = try? JSONDecoder().decode(Self.self, from: data),
              (0...12).contains(command.expires - Date().timeIntervalSince1970) else { return }
        do {
            try FileManager.default.removeItem(at: request)
            let response = try JSONSerialization.data(withJSONObject: perform(command))
            let name = command.token.uuidString.lowercased() + ".json"
            try response.write(to: folder.appendingPathComponent(name), options: .atomic)
        } catch { return }
    }
}
