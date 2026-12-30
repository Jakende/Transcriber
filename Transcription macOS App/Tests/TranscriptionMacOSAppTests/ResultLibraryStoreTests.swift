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
