import Foundation

enum ResultLibraryStore {
    private static let archivedKey = "transcription.archivedResultIDs"

    static func missingSourceIDs(in results: [TranscriptionResult], excluding archived: Set<String>) -> Set<String> {
        Set(results.compactMap { result in
            guard !archived.contains(result.id),
                  !FileManager.default.fileExists(atPath: result.sourceURL.path) else { return nil }
            return result.id
        })
    }

    static func archivedIDs() -> Set<String> {
        Set(UserDefaults.standard.stringArray(forKey: archivedKey) ?? [])
    }

    static func saveArchivedIDs(_ ids: Set<String>) {
        UserDefaults.standard.set(ids.sorted(), forKey: archivedKey)
    }
}
