import XCTest
@testable import TranscriptionMacOSApp

final class ResultLibraryStoreTests: XCTestCase {
    func testMissingSourcesAreCheckedPerResultAndRecheckedAfterReconnect() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let source = root.appendingPathComponent("audio.mp3")
        let results = (0...2).map {
            TranscriptionResult(sourceURL: source, documentURL: root.appendingPathComponent("\($0).json"),
                                outputs: [:], speakerCount: 1, segmentCount: 1)
        }
        let archived: Set<String> = [results[0].id]
        XCTAssertEqual(ResultLibraryStore.missingSourceIDs(in: results, excluding: archived),
                       [results[1].id, results[2].id])
        try Data([1]).write(to: source)
        XCTAssertTrue(ResultLibraryStore.missingSourceIDs(in: results, excluding: archived).isEmpty)
    }
}

extension ResultLibraryStoreTests {
    func testCleanupExcludesActiveAvailableAndDisconnectedVolumes() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let missing = root.appendingPathComponent("missing.wav")
        let present = root.appendingPathComponent("present.wav")
        try Data([42]).write(to: present)
        let offline = URL(fileURLWithPath: "/Volumes/\(UUID().uuidString)/test.wav")
        let results = [missing, missing, present, offline].enumerated().map { index, source in
            TranscriptionResult(sourceURL: source, documentURL: root.appendingPathComponent("\(index).transcript.json"),
                                outputs: [:], speakerCount: 0, segmentCount: 1)
        }
        let archived = Set(results.dropFirst().map(\.id))
        XCTAssertEqual(ResultLibraryStore.missingArchived(results, archived: archived), [results[1]])
        try Data([1]).write(to: missing)
        XCTAssertTrue(ResultLibraryStore.missingArchived(results, archived: archived).isEmpty)
    }

    func testArchiveTrashAndRestoreOnlyInternalRecords() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: root) }
        let output = root.appendingPathComponent("export.md")
        try Data("export".utf8).write(to: output)
        let records = try (1...2).map { index in
            let url = root.appendingPathComponent("\(UUID().uuidString).transcript.json")
            try Data([UInt8(index)]).write(to: url)
            return try ResultLibraryStore.trashRecord(
                TranscriptionResult(sourceURL: root.appendingPathComponent("missing.wav"),
                                    documentURL: url, outputs: ["markdown": output.path],
                                    speakerCount: 0, segmentCount: 1))
        }
        for (index, record) in records.enumerated() {
            XCTAssertFalse(FileManager.default.fileExists(atPath: record.original.path))
            XCTAssertTrue(FileManager.default.fileExists(atPath: record.trash.path))
            try Data([9]).write(to: record.original)
            XCTAssertThrowsError(try record.restore())
            XCTAssertEqual(try Data(contentsOf: record.original), Data([9]))
            try FileManager.default.removeItem(at: record.original)
            try record.restore()
            XCTAssertEqual(try Data(contentsOf: record.original), Data([UInt8(index + 1)]))
        }
        XCTAssertEqual(try Data(contentsOf: output), Data("export".utf8))
    }
}
