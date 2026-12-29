import XCTest
@testable import TranscriptionMacOSApp

final class VoiceLibraryTests: XCTestCase {
    let v = [1.0] + Array(repeating: 0.0, count: 255)

    func testMultiRecordingAndConcurrentChanges() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: dir) }
        let db = VoiceLibrary(url: dir.appendingPathComponent("voices.json"))
        let before = ["Anna": ["one:A": v]]
        var after = before
        after["Anna"]?["two:B"] = v
        try db.commit(before, replacing: [:])
        try db.commit(after, replacing: before)
        XCTAssertEqual(try db.read()["Anna"]?.count, 2)
        XCTAssertThrowsError(try db.commit([:], replacing: before))
        XCTAssertEqual(try db.read(), after)
        try db.commit([:], replacing: after)
        XCTAssertEqual(try db.read(), [:])
    }

    func testImportAddsWithoutReassignment() throws {
        let archive = VoiceLibrary.Archive(model: VoiceLibrary.model, profiles: ["Anna": ["two:B": v]])
        let data = try JSONEncoder().encode(archive)
        let next = try VoiceLibrary.importing(data, into: ["Anna": ["one:A": v]])
        XCTAssertEqual(next["Anna"]?.count, 2)
        XCTAssertEqual(try VoiceLibrary.importing(data, into: next), next)
        XCTAssertThrowsError(try VoiceLibrary.importing(data, into: ["Other": ["two:B": v]]))
        XCTAssertThrowsError(try VoiceLibrary.validate(["Anna": ["one:A": [1.0]]]))
    }

    func testTwoSpeakersRemainSeparate() {
        let doc = TranscriptDocument(id: "test", sourcePath: "/tmp/x", sourceFile: "x", language: "de",
            model: "turbo", device: "metal", engine: "whisper.cpp", created: "", fpsTimecode: 25,
            timecodes: false, diarization: true, speakerNames: ["A": "Anna", "B": "Ben"],
            speakerRegions: [SpeakerRegion(start: 0, end: 9, speaker: "A"),
                             SpeakerRegion(start: 9, end: 13, speaker: "B")], segments: [], outputs: [:])
        let rows = VoiceReference.references(doc)
        XCTAssertEqual(rows.map(\.id), ["test:A", "test:B"])
        XCTAssertEqual(rows.map(\.seconds), [8, 4])
    }
}

extension VoiceLibraryTests {
    func testScanConfirmsOnlySelectedMatchesAcrossProfiles() throws {
        func match(_ id: String, _ person: String) -> VoiceScan.Match {
            .init(id: id, profile: person, title: "Test", path: "test.wav", speaker: "", transcript: "",
                  start: 1, end: 7, score: 0.8, vector: v)
        }
        let scan = VoiceScan(matches: [match("1", "A"), match("2", "B"), match("3", "A")],
                             processed: 3, skipped: 0, linked: 3, issues: [])
        let profiles = ["A": ["oldA": v], "B": ["oldB": v]]
        let updated = try scan.adding(["1", "2"], to: profiles)
        XCTAssertEqual(updated["A"]?.count, 2)
        XCTAssertEqual(updated["B"]?.count, 2)
        XCTAssertNil(updated["A"]?["3"])
        XCTAssertThrowsError(try scan.adding(["1"], to: updated))
        XCTAssertThrowsError(try scan.adding(["missing"], to: profiles))
    }
}
