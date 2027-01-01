import AppKit
import Foundation

@MainActor
final class TranscriptionController: ObservableObject {
    @Published var openEditors = Set<String>()
    @Published var repairing = false
    @Published var files: [SelectedMediaFile] = []
    @Published var results: [TranscriptionResult] = []
    @Published var logEntries = [LogEntry(timestamp: Date(), message: "Bereit.", kind: .info)]
    @Published var progressLine = "Bereit"
    @Published var progressValue = 0.0
    @Published var isRunning = false
    @Published private(set) var archivedResultIDs: Set<String> = []

    let runner = PythonTranscriptionRunner()
    private var activeFiles: [SelectedMediaFile] = []
    private var startedAt: Date?

    init() {
        archivedResultIDs = ResultLibraryStore.archivedIDs()
        results = runner.loadStoredResults()
        files = PendingQueueStore.load()
            .filter { FileManager.default.fileExists(atPath: $0.url.path) && MediaFileSupport.isSupported($0.url) }
        if !results.isEmpty {
            logEntries = [LogEntry(
                timestamp: Date(),
                message: "\(results.count) gespeicherte\(results.count == 1 ? "s Ergebnis" : " Ergebnisse") wiederhergestellt.",
                kind: .info
            )]
        }
    }

    func reloadLibrary() {
        UserDefaults.standard.synchronize()
        archivedResultIDs = ResultLibraryStore.archivedIDs()
        results = runner.loadStoredResults()
        files = PendingQueueStore.load()
        lastArchiveBatch = lastArchiveBatch.intersection(archivedResultIDs)
        progressLine = "Bibliothek aktualisiert"
    }

    func addFiles(_ urls: [URL]) {
        var seen = Set(files.map { $0.url.standardizedFileURL })
        var additions: [SelectedMediaFile] = []
        var rejected = 0
        for rawURL in urls {
            let url = rawURL.standardizedFileURL
            guard MediaFileSupport.isSupported(url) else {
                rejected += 1
                continue
            }
            guard seen.insert(url).inserted else { continue }
            additions.append(SelectedMediaFile(url: url, podcastMetadata: PodcastDownloadRegistry.metadata(for: url)))
        }
        files.append(contentsOf: additions)
        PendingQueueStore.save(files)
        if !additions.isEmpty {
            appendLog("\(additions.count) Datei\(additions.count == 1 ? "" : "en") hinzugefügt.", kind: .info)
        }
        if rejected > 0 {
            appendLog("\(rejected) nicht unterstützte Datei\(rejected == 1 ? "" : "en") übersprungen.", kind: .error)
        }
    }

    func addDownloadedMediaFiles(_ additions: [SelectedMediaFile]) {
        var seen = Set(files.map { $0.url.standardizedFileURL })
        let newFiles = additions.filter { seen.insert($0.url.standardizedFileURL).inserted }
        files.append(contentsOf: newFiles)
        PendingQueueStore.save(files)
        for file in newFiles where file.podcastMetadata != nil {
            PodcastDownloadRegistry.register(file)
        }
        if !newFiles.isEmpty {
            appendLog("\(newFiles.count) heruntergeladene Mediendatei\(newFiles.count == 1 ? "" : "en") zur Warteschlange hinzugefügt.", kind: .success)
        }
    }

    func remove(_ file: SelectedMediaFile) {
        files.removeAll { $0.id == file.id }
        PendingQueueStore.save(files)
    }

    func clearFiles() {
        files.removeAll()
        PendingQueueStore.save(files)
    }

    func start(settings: TranscriptionSettings) {
        start(files: files, settings: settings)
    }

    func start(files selectedFiles: [SelectedMediaFile], settings: TranscriptionSettings) {
        guard !selectedFiles.isEmpty, !settings.outputFormats.isEmpty, !isRunning else { return }
        activeFiles = selectedFiles
        progressValue = 0
        startedAt = Date()
        progressLine = "Bereite Stapel vor …"
        isRunning = true
        appendLog("Transkription gestartet.", kind: .info)
        Task { [self] in
            do {
                try await runner.run(files: selectedFiles, settings: settings) { event in
                    self.handle(event)
                } onDiagnostic: { line in
                    self.appendLog(line, kind: .info)
                }
                if isRunning {
                    progressValue = 1
                    progressLine = "Abgeschlossen"
                    appendLog("Stapel abgeschlossen.", kind: .success)
                }
            } catch {
                if isRunning {
                    progressLine = "Fehlgeschlagen"
                    appendLog(error.localizedDescription, kind: .error)
                }
            }
            isRunning = false
        }
    }

    func cancel() {
        guard isRunning else { return }
        runner.cancel()
        isRunning = false
        progressLine = "Abgebrochen"
        appendLog("Verarbeitung abgebrochen; fertige Ergebnisse bleiben erhalten.", kind: .error)
    }

    func importVTT(vttURL: URL, audioURL: URL?) throws -> TranscriptionResult {
        let document = try VTTParser.parse(vttURL: vttURL, audioURL: audioURL)
        let documentURL = try runner.store(document: document)
        let result = TranscriptionResult(
            sourceURL: audioURL ?? vttURL,
            documentURL: documentURL,
            outputs: [:],
            speakerCount: document.speakerNames.count,
            segmentCount: document.segments.count
        )
        upsert(result)
        appendLog("VTT importiert: \(vttURL.lastPathComponent)", kind: .success)
        return result
    }

    func relink(in directory: URL) async -> String {
        guard !isRunning, !runner.isRunning, !repairing, openEditors.isEmpty else {
            return "Bitte zuerst die Bearbeitungsfenster schließen und laufende Vorgänge beenden."
        }
        repairing = true
        let access = directory.startAccessingSecurityScopedResource()
        defer {
            if access { directory.stopAccessingSecurityScopedResource() }
            results = runner.loadStoredResults()
            repairing = false
        }
        do {
            let (count, issues) = try await runner.relink(in: directory) { self.progressLine = "Prüfe " + $0 }
            for issue in issues { appendLog(issue, kind: .info) }
            progressLine = "Ordnersuche abgeschlossen"
            return "\(count) Quellen neu verknüpft." + (issues.isEmpty ? "" : " \(issues.count) Hinweise unter „Aktivität“.")
        } catch {
            progressLine = "Ordnersuche fehlgeschlagen"
            return error.localizedDescription
        }
    }

    func reveal(result: TranscriptionResult) {
        let paths = [result.outputs["markdown"]].compactMap { $0 } + Array(result.outputs.values) + [result.sourceURL.path]
        if let path = paths.first(where: { FileManager.default.fileExists(atPath: $0) }) {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        } else {
            appendLog("Keine verknüpfte Datei erreichbar. Bitte den Ordner neu verknüpfen.", kind: .error)
        }
    }

    func isArchived(_ result: TranscriptionResult) -> Bool {
        archivedResultIDs.contains(result.id)
    }

    @Published private(set) var lastArchiveBatch = Set<String>()

    func archiveMissingSources(confirmed: Set<String>) {
        let missing = ResultLibraryStore.missingSourceIDs(in: results, excluding: archivedResultIDs)
        let batch = confirmed.intersection(missing)
        guard !batch.isEmpty else { return }
        lastArchiveBatch = batch
        archivedResultIDs.formUnion(batch)
        ResultLibraryStore.saveArchivedIDs(archivedResultIDs)
    }

    func undoArchiveBatch() {
        archivedResultIDs.subtract(lastArchiveBatch)
        lastArchiveBatch.removeAll()
        ResultLibraryStore.saveArchivedIDs(archivedResultIDs)
    }

    func toggleArchive(_ result: TranscriptionResult) {
        lastArchiveBatch.remove(result.id)
        if archivedResultIDs.contains(result.id) {
            archivedResultIDs.remove(result.id)
        } else {
            archivedResultIDs.insert(result.id)
        }
        ResultLibraryStore.saveArchivedIDs(archivedResultIDs)
    }

    @Published private(set) var trashedArchive: [ResultLibraryStore.TrashedRecord] = []

    var canCleanArchive: Bool {
        !isRunning && !runner.isRunning && !repairing && openEditors.isEmpty
    }

    func trashMissingArchive(_ preview: [TranscriptionResult]) {
        guard canCleanArchive else { return }
        let current = ResultLibraryStore.archivedIDs()
        let candidates = runner.loadStoredResults().filter { preview.contains($0) }
        var moved: [ResultLibraryStore.TrashedRecord] = []
        for result in ResultLibraryStore.missingArchived(candidates, archived: current) {
            do {
                moved.append(try ResultLibraryStore.trashRecord(result))
            } catch {
                appendLog("Papierkorb · \(result.sourceURL.lastPathComponent) · \(error.localizedDescription)", kind: .error)
            }
        }
        if !moved.isEmpty {
            trashedArchive = moved
            let ids = Set(moved.map { $0.original.standardizedFileURL.path })
            ResultLibraryStore.saveArchivedIDs(current.subtracting(ids))
            lastArchiveBatch.subtract(ids)
        }
        results = runner.loadStoredResults()
        archivedResultIDs = ResultLibraryStore.archivedIDs()
        progressLine = "\(moved.count) von \(preview.count) Archiv-Einträgen im Papierkorb"
        appendLog(progressLine, kind: moved.count == preview.count ? .success : .error)
    }

    func undoArchiveTrash() {
        guard canCleanArchive else { return }
        var restored = Set<String>()
        var remaining: [ResultLibraryStore.TrashedRecord] = []
        for record in trashedArchive {
            do {
                try record.restore()
                restored.insert(record.original.standardizedFileURL.path)
            } catch {
                remaining.append(record)
                appendLog("Wiederherstellung fehlgeschlagen · \(error.localizedDescription)", kind: .error)
            }
        }
        trashedArchive = remaining
        archivedResultIDs = ResultLibraryStore.archivedIDs().union(restored)
        ResultLibraryStore.saveArchivedIDs(archivedResultIDs)
        results = runner.loadStoredResults()
        progressLine = "\(restored.count) im Archiv wiederhergestellt"
        appendLog(progressLine, kind: remaining.isEmpty ? .success : .error)
    }

    func moveInternalRecordToTrash(_ result: TranscriptionResult) {
        NSWorkspace.shared.recycle([result.documentURL]) { [weak self] _, error in
            Task { @MainActor in
                guard let self else { return }
                if let error {
                    self.appendLog("Ergebnis konnte nicht in den Papierkorb bewegt werden: \(error.localizedDescription)", kind: .error)
                    return
                }
                self.results.removeAll { $0.id == result.id }
                self.lastArchiveBatch.remove(result.id)
                self.archivedResultIDs.remove(result.id)
                ResultLibraryStore.saveArchivedIDs(self.archivedResultIDs)
                self.appendLog("Interner Bearbeitungsstand in den Papierkorb bewegt: \(result.sourceURL.lastPathComponent)", kind: .success)
            }
        }
    }

    func updateResult(_ result: TranscriptionResult, document: TranscriptDocument) {
        var updated = result
        updated.outputs = document.outputs
        updated.speakerCount = SpeakerEditingSupport.labels(in: document).count
        updated.segmentCount = document.segments.count
        upsert(updated)
    }

    func clearLog() {
        logEntries = [LogEntry(timestamp: Date(), message: "Bereit.", kind: .info)]
        if !isRunning { progressLine = "Bereit" }
    }

    func appendLog(_ message: String, kind: LogEntry.Kind) {
        let clean = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return }
        logEntries.append(LogEntry(timestamp: Date(), message: clean, kind: kind))
    }

    private func handle(_ event: RunnerEvent) {
        switch event.type {
        case "progress":
            let index = fileIndex(from: event.fileID)
            progressValue = (Double(index) + Double(event.percent ?? 0) / 100) / Double(max(1, activeFiles.count))
            progressLine = "Datei \(index + 1) von \(activeFiles.count): \(event.message ?? event.stage ?? "Verarbeitung")"
        case "diagnostic":
            if let message = event.message { appendLog(message, kind: .info) }
        case "result":
            guard let source = event.sourcePath, let document = event.documentPath else { return }
            let result = TranscriptionResult(
                sourceURL: URL(fileURLWithPath: source),
                documentURL: URL(fileURLWithPath: document),
                outputs: event.outputs ?? [:],
                speakerCount: event.speakerCount ?? 0,
                segmentCount: event.segmentCount ?? 0
            )
            upsert(result)
            appendLog("Gespeichert: \(result.sourceURL.lastPathComponent)", kind: .success)
        case "warning":
            appendLog("Hinweis: " + (event.message ?? ""), kind: .error)
        case "file_error", "fatal_error":
            appendLog(event.message ?? "Unbekannter Fehler", kind: .error)
        case "cancelled":
            progressLine = "Abgebrochen"
        case "batch_complete":
            progressLine = "\(event.succeeded ?? 0) abgeschlossen, \(event.failed ?? 0) fehlgeschlagen"
        default: break
        }
    }

    private func fileIndex(from fileID: String?) -> Int {
        guard let fileID, let value = Int(fileID.replacingOccurrences(of: "file-", with: "")) else { return 0 }
        return value
    }

    private func upsert(_ result: TranscriptionResult) {
        if let index = results.firstIndex(where: { $0.id == result.id }) {
            results[index] = result
        } else {
            results.insert(result, at: 0)
        }
    }

    func elapsed(at date: Date) -> String {
        let seconds = date.timeIntervalSince(startedAt ?? date)
        let value = max(0, Int(seconds.rounded()))
        return value >= 3600 ? String(format: "%d:%02d:%02d", value / 3600, (value % 3600) / 60, value % 60) : String(format: "%02d:%02d", value / 60, value % 60)
    }
}
