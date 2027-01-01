import XCTest
@testable import TranscriptionMacOSApp

final class TranscriptionEngineTests: XCTestCase {
    func testStandardKeepsAllModelsAndDefaultsToTurbo() {
        XCTAssertEqual(TranscriptionEngine.standard.models, WhisperModel.allCases)
        XCTAssertEqual(TranscriptionEngine.standard.model(for: ""), .turbo)
    }

    func testExperimentalRejectsStoredTurboAndPreservesMedium() {
        XCTAssertEqual(TranscriptionEngine.blood.models, [.small, .medium])
        XCTAssertEqual(TranscriptionEngine.blood.model(for: "turbo"), .small)
        XCTAssertEqual(TranscriptionEngine.blood.model(for: "medium"), .medium)
    }
}
