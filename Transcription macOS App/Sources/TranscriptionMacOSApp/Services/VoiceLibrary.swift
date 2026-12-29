import Foundation
import Darwin

struct VoiceReference: Identifiable, Codable {
    let id: String
    let path: String
    let title: String
    let speaker: String
    let date: String
    var clips: [SpeakerRegion]

    var seconds: Double { clips.reduce(0) { $0 + min(8, $1.end - $1.start) } }
    var available: Bool { FileManager.default.isReadableFile(atPath: path) && !path.lowercased().hasSuffix(".vtt") }

    static func references(_ doc: TranscriptDocument) -> [Self] {
        let turns = doc.speakerRegions.isEmpty ? doc.segments.map {
            SpeakerRegion(start: $0.start, end: $0.end, speaker: $0.speaker ?? "")
        } : doc.speakerRegions
        let labels = Set(turns.map(\.speaker))
        return labels.sorted().compactMap { label in
            if label.isEmpty && labels.count > 1 { return nil }
            let clips = turns.filter { $0.speaker == label && $0.start >= 0 && $0.end - $0.start >= 1.5 }
                .sorted { $0.end - $0.start > $1.end - $1.start }.prefix(3)
            return Self(id: doc.id + ":" + label, path: doc.sourcePath, title: doc.sourceFile,
                        speaker: label.isEmpty ? "Ohne Zuordnung · nur bei einer Stimme" : (doc.speakerNames[label] ?? label),
                        date: doc.created, clips: Array(clips))
        }
    }
}

struct VoiceLibrary {
    typealias Samples = [String: [Double]]
    typealias Profiles = [String: Samples]
    struct Archive: Codable {
        let model: String
        let profiles: Profiles
    }
    static let model = "voxceleb_resnet293_LM.onnx"
    static let local = Self(url: FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Transcription macOS/voices.json"))
    let url: URL

    static func error(_ text: String) -> NSError {
        NSError(domain: "Stimmprofile", code: 1, userInfo: [NSLocalizedDescriptionKey: text])
    }

    static func validate(_ profiles: Profiles) throws {
        var seen = Set<String>()
        for (name, samples) in profiles {
            guard !name.isEmpty, name.count <= 60, !samples.isEmpty,
                  name == name.trimmingCharacters(in: .whitespacesAndNewlines),
                  name.range(of: #"^Sprecher [0-9]+$"#, options: .regularExpression) == nil,
                  name.rangeOfCharacter(from: .controlCharacters) == nil else {
                throw error("Bitte einen eindeutigen Namen mit bis zu 60 Zeichen verwenden.")
            }
            for (key, vector) in samples {
                guard !key.isEmpty, seen.insert(key).inserted, vector.count == 256,
                      vector.allSatisfy({ $0.isFinite && abs($0) <= 1.001 }),
                      (0.99...1.01).contains(vector.reduce(0) { $0 + $1 * $1 }) else {
                    throw error("Ungültige oder mehrfach zugeordnete Stimmreferenz.")
                }
            }
        }
    }

    func read() throws -> Profiles {
        guard FileManager.default.fileExists(atPath: url.path) else { return [:] }
        return try JSONDecoder().decode(Profiles.self, from: Data(contentsOf: url))
    }

    // Use the same lock as the transcript editor's Python helper.
    func commit(_ next: Profiles, replacing previous: Profiles) throws {
        try Self.validate(next)
        let fm = FileManager.default
        let folder = url.deletingLastPathComponent()
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let fd = open(url.deletingPathExtension().appendingPathExtension("lock").path, O_CREAT | O_RDWR, 0o600)
        guard fd >= 0 else { throw Self.error("Profilspeicher nicht erreichbar.") }
        defer { close(fd) }
        guard flock(fd, LOCK_EX | LOCK_NB) == 0, try read() == previous else {
            throw Self.error("Profile wurden parallel bearbeitet. Bitte neu laden.")
        }
        let temp = folder.appendingPathComponent(UUID().uuidString)
        let data = try JSONEncoder().encode(next)
        guard fm.createFile(atPath: temp.path, contents: data, attributes: [.posixPermissions: 0o600]) else {
            throw Self.error("Profil konnte nicht gespeichert werden.")
        }
        defer { try? fm.removeItem(at: temp) }
        guard rename(temp.path, url.path) == 0 else { throw Self.error("Speichern fehlgeschlagen.") }
    }

    static func importing(_ data: Data, into existing: Profiles) throws -> Profiles {
        let archive = try JSONDecoder().decode(Archive.self, from: data)
        guard archive.model == model, !archive.profiles.isEmpty else { throw error("Inkompatibles Profilarchiv.") }
        try validate(archive.profiles)
        var next = existing
        for (name, samples) in archive.profiles {
            for (key, value) in samples {
                if let previous = next[name]?[key], previous != value {
                    throw error("Eine Referenz für \(name) weicht ab. Import abgebrochen.")
                }
                next[name, default: [:]][key] = value
            }
        }
        try validate(next)
        return next
    }
}
