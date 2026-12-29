import XCTest
@testable import TranscriptionMacOSApp

final class DownloadStorageTests: XCTestCase {
    func testCapacityFallback() {
        XCTAssertEqual(DownloadStorage.available(important: 0, ordinary: 900), 900)
        XCTAssertEqual(DownloadStorage.available(important: 1, ordinary: 900), 1)
        XCTAssertEqual(DownloadStorage.available(important: nil, ordinary: 0), 0)
        XCTAssertNil(DownloadStorage.available(important: nil, ordinary: nil))
    }

    func testWorkspace() throws {
        let root = ProcessInfo.processInfo.environment["TEST_MEDIA_DIR"].map { URL(fileURLWithPath: $0) } ?? FileManager.default.temporaryDirectory
        XCTAssertGreaterThan(try XCTUnwrap(DownloadStorage.capacity(at: root)), 0)
        let dir = try DownloadStorage.workspace(in: root)
        defer { try? FileManager.default.removeItem(at: dir) }
        XCTAssertEqual(dir.deletingLastPathComponent().path, root.path)
        let file = dir.appendingPathComponent("probe")
        try Data([1]).write(to: file)
        XCTAssertEqual(try Data(contentsOf: file), Data([1]))
        XCTAssertThrowsError(try DownloadStorage.workspace(in: dir.appendingPathComponent("missing")))
    }
}
