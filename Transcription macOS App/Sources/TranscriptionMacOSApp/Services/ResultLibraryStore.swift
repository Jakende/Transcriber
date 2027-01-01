import Foundation
import Darwin

enum ResultLibraryStore {
    private static let archivedKey = "transcription.archivedResultIDs"

    static func missingSourceIDs(in results: [TranscriptionResult], excluding archived: Set<String>) -> Set<String> {
        Set(results.compactMap { result in
            guard !archived.contains(result.id),
                  !FileManager.default.fileExists(atPath: result.sourceURL.path) else { return nil }
            return result.id
        })
    }

    // A disconnected disk or denied access is not evidence that the file is gone.
    static func missingArchived(_ results: [TranscriptionResult], archived: Set<String>) -> [TranscriptionResult] {
        let mounts = FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys: nil, options: []) ?? []
        return results.filter { result in
            guard archived.contains(result.id), result.sourceURL.isFileURL else { return false }
            let source = result.sourceURL.standardizedFileURL
            let parts = source.pathComponents
            if parts.starts(with: ["/", "Volumes"]) {
                guard parts.count > 3, mounts.contains(where: {
                    $0.standardizedFileURL.path == "/Volumes/" + parts[2]
                }) else { return false }
            }
            var info = stat()
            return lstat(source.path, &info) == -1 && errno == ENOENT
        }
    }

    struct TrashedRecord {
        let original: URL
        let trash: URL

        func restore() throws {
            // moveItem refuses to overwrite a replacement document.
            try FileManager.default.moveItem(at: trash, to: original)
        }
    }

    static func trashRecord(_ result: TranscriptionResult) throws -> TrashedRecord {
        let url = result.documentURL
        let values = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
        guard url.lastPathComponent.hasSuffix(".transcript.json"),
              values.isRegularFile == true, values.isSymbolicLink != true else {
            throw CocoaError(.fileWriteNoPermission)
        }
        var destination: NSURL?
        try FileManager.default.trashItem(at: url, resultingItemURL: &destination)
        guard let destination else { throw CocoaError(.fileWriteUnknown) }
        return TrashedRecord(original: url, trash: destination as URL)
    }

    static func archivedIDs() -> Set<String> {
        Set(UserDefaults.standard.stringArray(forKey: archivedKey) ?? [])
    }

    static func saveArchivedIDs(_ ids: Set<String>) {
        UserDefaults.standard.set(ids.sorted(), forKey: archivedKey)
    }
}
