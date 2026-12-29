import Foundation

enum DownloadStorage {
    static func available(important: Int64?, ordinary: Int?) -> Int64? {
        // ExFAT can return zero for the purgeable-space estimate even when writable.
        if let important, important > 0 { return important }
        return ordinary.map(Int64.init) ?? important
    }

    static func capacity(at directory: URL) -> Int64? {
        let important = try? directory.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        let ordinary = try? directory.resourceValues(forKeys: [.volumeAvailableCapacityKey])
        return available(important: important?.volumeAvailableCapacityForImportantUsage,
                         ordinary: ordinary?.volumeAvailableCapacity)
    }

    static func workspace(in directory: URL) throws -> URL {
        let folder = directory.appendingPathComponent(".transcription-" + UUID().uuidString, isDirectory: true)
        // Do not recreate an unmounted volume under /Volumes.
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        return folder
    }
}
