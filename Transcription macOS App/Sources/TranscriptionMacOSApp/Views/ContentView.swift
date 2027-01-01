import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @EnvironmentObject private var controller: TranscriptionController
    @Environment(\.openWindow) private var openWindow
    @AppStorage("transcription.language") private var languageRaw = TranscriptLanguage.german.rawValue
    @AppStorage("transcription.engine") private var selectedEngine = TranscriptionEngine.standard
    @AppStorage("transcription.bloodModel") private var bloodModelRaw = WhisperModel.small.rawValue
    @AppStorage("transcription.model") private var modelRaw = WhisperModel.turbo.rawValue
    @AppStorage("transcription.timecodes") private var includeTimecodes = true
    @AppStorage("transcription.diarization") private var diarizationEnabled = true
    @AppStorage("transcription.exactCount") private var exactCount = 2
    @AppStorage("transcription.speakerRange") private var speakerRangeRaw = SpeakerRange.automatic.rawValue
    @AppStorage("transcription.separation") private var separationRaw = SeparationPreset.normal.rawValue
    @AppStorage("transcription.outputVTT") private var outputVTT = false
    @AppStorage("transcription.outputTXT") private var outputTXT = false
    @AppStorage("transcription.outputCSV") private var outputCSV = false
    @AppStorage("transcription.outputSRT") private var outputSRT = false
    @AppStorage("transcription.outputMarkdown") private var outputMarkdown = true
    @AppStorage("transcription.useSourceFolder") private var useSourceFolder = true
    @State private var outputFolder: URL?
    @State private var dropTargeted = false
    @State private var repairReport = ""
    @State private var resultSearch = ""
    @AppStorage("transcription.showArchivedResults") private var showArchivedResults = false
    @State private var pendingResultDeletion: TranscriptionResult?
    @State private var showDiagnostics = false
    @State private var showVoices = false
    @State private var showGlossaryManager = false
    @State private var showMediaBrowser = false

    init() {
        _outputFolder = State(initialValue: BookmarkStore.loadOutputFolder())
    }

    var body: some View {
        NavigationSplitView {
            sidebar
        } detail: {
            detail
        }
        .disabled(controller.repairing)
        .onReceive(Timer.publish(every: 0.8, tolerance: 0.2, on: .main, in: .common).autoconnect()) { _ in
            CLIRequest.poll(handleCLI)
        }
        .alert("Dateiverknüpfungen", isPresented: Binding(get: { !repairReport.isEmpty }, set: { if !$0 { repairReport = "" } })) {
            Button("OK") { repairReport = "" }
        } message: { Text(repairReport) }
        .alert(item: $pendingResultDeletion) { result in
            Alert(
                title: Text("Bearbeitungsstand in den Papierkorb bewegen?"),
                message: Text("Der interne Bearbeitungsstand für „\(result.sourceURL.lastPathComponent)“ wird entfernt. Quelldatei und bereits exportierte Dateien bleiben erhalten."),
                primaryButton: .destructive(Text("In den Papierkorb")) {
                    controller.moveInternalRecordToTrash(result)
                },
                secondaryButton: .cancel()
            )
        }
        .sheet(isPresented: $showVoices) { VoiceManagerView().environmentObject(controller) }
        .sheet(isPresented: $showDiagnostics) {
            DiagnosticsView(runner: controller.runner)
        }
        .sheet(isPresented: $showGlossaryManager) {
            GlossaryManagerView()
        }
        .sheet(isPresented: $showMediaBrowser) {
            MediaBrowserView(settingsProvider: { settings }) { files, autostart, snapshot in
                controller.addDownloadedMediaFiles(files)
                if autostart { controller.start(files: files, settings: snapshot) }
            }
        }
    }

    private func handleCLI(_ request: CLIRequest) -> [String: Any] {
        switch request.action {
        case "status":
            return ["running": controller.isRunning, "repairing": controller.repairing,
                    "progress": controller.progressValue, "message": controller.progressLine,
                    "queue": controller.files.map { $0.url.path }, "editors": Array(controller.openEditors),
                    "log": controller.logEntries.map {
                        ["time": ISO8601DateFormatter().string(from: $0.timestamp),
                         "level": String(describing: $0.kind), "message": $0.message]
                    }]
        case "refresh":
            guard !controller.isRunning && !controller.repairing && controller.openEditors.isEmpty else {
                return ["error": "Bitte zuerst die Bearbeitungsfenster schließen und laufende Vorgänge beenden."]
            }
            controller.reloadLibrary()
            outputFolder = BookmarkStore.loadOutputFolder()
        case "open":
            guard let result = controller.results.first(where: { $0.documentURL.lastPathComponent == request.id + ".transcript.json" })
                else { return ["error": "Ergebnis nicht geladen. Bibliothek aktualisieren."] }
            openEditor(result)
        case "cancel": controller.cancel()
        case "clear_log": controller.clearLog()
        case "start":
            guard canRun && !controller.isRunning && !controller.repairing else { return ["error": "Kein Start möglich."] }
            controller.start(settings: settings)
        default: return ["error": "Unbekannter Befehl."]
        }
        return ["ok": true]
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    Button("Dateien hinzufügen") { selectFiles() }
                    Button("Medien laden") { showMediaBrowser = true }
                        .disabled(controller.isRunning)
                }
                HStack(spacing: 8) {
                    Button("VTT importieren") { importVTT() }
                    Spacer()
                    Button("Leeren") { controller.clearFiles() }
                        .disabled(controller.files.isEmpty || controller.isRunning)
                }
            }
            if controller.files.isEmpty {
                VStack(spacing: 8) {
                    Image(systemName: "waveform.badge.plus")
                        .font(.system(size: 32))
                        .foregroundStyle(dropTargeted ? Color.accentColor : Color.secondary)
                    Text(dropTargeted ? "Dateien hier ablegen" : "Keine Dateien ausgewählt")
                        .font(.headline)
                    Text("Audio, Video oder heruntergeladene Medien hinzufügen.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                List {
                    ForEach(controller.files) { file in
                        HStack {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(file.name).lineLimit(1)
                                Text(file.folder).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            Spacer()
                            Button { controller.remove(file) } label: {
                                Image(systemName: "xmark.circle.fill")
                            }
                            .buttonStyle(.plain)
                            .foregroundStyle(.secondary)
                            .disabled(controller.isRunning)
                        }
                        .padding(.vertical, 3)
                    }
                    .onMove { controller.files.move(fromOffsets: $0, toOffset: $1) }
                }
                .listStyle(.sidebar)
            }
        }
        .padding()
        .navigationSplitViewColumnWidth(min: 292, ideal: 330, max: 410)
        .overlay {
            RoundedRectangle(cornerRadius: 10).stroke(Color.accentColor, lineWidth: 2)
                .padding(6).opacity(dropTargeted ? 1 : 0).allowsHitTesting(false)
                .feedback(for: dropTargeted)
        }
        .onDrop(of: [UTType.fileURL.identifier], isTargeted: $dropTargeted, perform: receiveDrop)
    }

    private var detail: some View {
        GeometryReader { bounds in
            let compact = bounds.size.width < 630
            let short = bounds.size.height < 705
            VStack(alignment: .leading, spacing: short ? 10 : 16) {
                HStack {
                    Text("Transkription").font(.title2.bold())
                    Spacer()
                    Button("Stimmprofile") { showVoices = true }.disabled(controller.isRunning)
                    if compact {
                        Menu("Mehr") {
                            Button("Wörterbuch") { showGlossaryManager = true }
                            Button("System prüfen") { showDiagnostics = true }
                        }.fixedSize()
                    } else {
                        Button("Wörterbuch") { showGlossaryManager = true }
                        Button("System prüfen") { showDiagnostics = true }
                    }
                }
                settingsPanel(compact: compact, short: short)
                runBar
                Divider()
                if controller.results.isEmpty && controller.trashedArchive.isEmpty { logPanel } else { resultAndLogPanel }
            }
            .padding(short || compact ? 14 : 22)
        }
    }

    private var engine: TranscriptionEngine {
        TranscriptionEngine.bloodAvailable ? selectedEngine : .standard
    }

    private var selectedModel: Binding<String> {
        engine == .blood ? $bloodModelRaw : $modelRaw
    }

    private func settingsPanel(compact: Bool, short: Bool) -> some View {
        Grid(alignment: .leading, horizontalSpacing: compact ? 10 : 18, verticalSpacing: short ? 7 : 10) {
            GridRow {
                Text("Modus")
                Picker("Modus", selection: $selectedEngine) {
                    Text("Standard · whisper.cpp").tag(TranscriptionEngine.standard)
                    Text("Schnell · whisper.blood (experimentell)").tag(TranscriptionEngine.blood)
                        .disabled(!TranscriptionEngine.bloodAvailable)
                }
                .labelsHidden()
                .help(TranscriptionEngine.bloodAvailable ? "Die Modellwahl wird pro Modus gespeichert." : "Schnell benötigt Apple Silicon, macOS 15 und die gebündelte Engine.")
                .onAppear {
                    if !TranscriptionEngine.bloodAvailable { selectedEngine = .standard }
                }
            }
            GridRow {
                Text("Sprache")
                HStack {
                    Picker("Sprache", selection: $languageRaw) {
                        ForEach(TranscriptLanguage.allCases) { language in
                            Text(engine == .blood && language == .mixed ? "Automatisch pro Datei" : language.title)
                                .tag(language.rawValue)
                        }
                    }.labelsHidden()
                    if languageRaw == TranscriptLanguage.mixed.rawValue {
                        Text(engine == .blood ? "Bei Sprachwechseln können Passagen fehlen. Sprachen möglichst getrennt verarbeiten." : "Whisper erkennt Deutsch und Englisch automatisch innerhalb der Aufnahme.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            GridRow {
                Text("Whisper-Modell")
                Picker("Whisper-Modell", selection: selectedModel) {
                    ForEach(engine.models) { Text($0.title).tag($0.rawValue) }
                }.labelsHidden()
            }
            if engine == .blood {
                GridRow {
                    Text("Zeitmarken")
                    Text("Nur grobe Zeitmarken pro Abschnitt. Keine Sprechererkennung, Wortzeitmarken oder Wörterbuchvorgaben.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else {
                GridRow {
                    Text("Sprecher")
                    HStack(spacing: 12) {
                        Toggle("Sprecher erkennen", isOn: $diarizationEnabled)
                        Picker("Anzahl", selection: $speakerRangeRaw) {
                            ForEach(SpeakerRange.allCases) { Text($0.title).tag($0.rawValue) }
                        }
                        .labelsHidden()
                        .disabled(!diarizationEnabled)
                        if speakerRangeRaw == SpeakerRange.exact.rawValue {
                            TextField("Anzahl", value: $exactCount, format: .number.grouping(.never))
                                .frame(width: 48)
                                .transition(.opacity)
                                .disabled(!diarizationEnabled)
                            Stepper("Personen", value: $exactCount, in: 1...Int.max)
                                .labelsHidden()
                                .disabled(!diarizationEnabled)
                        }
                    }.feedback(for: speakerRangeRaw)
                }
                GridRow {
                    Text("Trennung")
                    HStack {
                        Picker("Trennung", selection: $separationRaw) {
                            ForEach(SeparationPreset.allCases) { Text($0.title).tag($0.rawValue) }
                        }
                        .labelsHidden()
                        .disabled(!diarizationEnabled)
                    }
                }
            }
            GridRow {
                Text("Ausgaben")
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) { outputOptions }.fixedSize()
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), alignment: .leading), count: 3), spacing: 6) {
                        outputOptions
                    }
                }
            }
            GridRow {
                Text("Speicherort")
                HStack {
                    Toggle("Neben Quelldatei", isOn: $useSourceFolder)
                    if !useSourceFolder {
                        Text(outputFolder?.path ?? "Kein Ziel gewählt").foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle).help(outputFolder?.path ?? "")
                        Spacer()
                        Button("Ordner wählen") { selectOutputFolder() }
                    }
                }
            }
        }
        .disabled(controller.isRunning)
        .padding(short || compact ? 10 : 16)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8))
    }

    @ViewBuilder private var outputOptions: some View {
        Toggle("Markdown", isOn: $outputMarkdown)
        Toggle("VTT", isOn: $outputVTT)
        Toggle("SRT", isOn: $outputSRT)
        Toggle("TXT", isOn: $outputTXT)
        Toggle("CSV", isOn: $outputCSV)
        Toggle("Zeitcodes", isOn: $includeTimecodes)
    }

    private var runBar: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text(selectionText).font(.headline).lineLimit(1)
                    .id(controller.files.count).transition(.opacity)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .feedback(for: controller.files.count)
                Text(controller.progressLine).font(.caption).foregroundStyle(controller.isRunning ? .primary : .secondary).lineLimit(1)
                if controller.isRunning {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text("Verstrichen \(controller.elapsed(at: context.date)) · \(Int(controller.progressValue * 100)) %")
                            .font(.caption2).monospacedDigit().foregroundStyle(.secondary)
                    }
                    ProgressView(value: controller.progressValue).frame(maxWidth: 320)
                }
            }
            Spacer()
            if controller.isRunning {
                Button("Abbrechen", role: .destructive) { controller.cancel() }
            }
            Button(controller.isRunning ? "Läuft …" : "Transkription starten") {
                controller.start(settings: settings)
            }
            .buttonStyle(.borderedProminent)
            .disabled(!canRun || controller.isRunning || (settings.diarizationEnabled && speakerRangeRaw == "exact" && exactCount < 1))
        }
    }

    private var archiveActions: some View {
        let missing = ResultLibraryStore.missingArchived(controller.results, archived: controller.archivedResultIDs)
        return HStack {
            Button(role: .destructive) {
                controller.trashMissingArchive(missing)
            } label: {
                Label("Archiv: Alle ohne Quelle löschen (\(missing.count))", systemImage: "trash")
            }
            .disabled(missing.isEmpty || !resultSearch.isEmpty)
            .help(resultSearch.isEmpty
                  ? "Nur interne Bearbeitungsstände im Archiv kommen in den Papierkorb. Exporte und getrennte Laufwerke bleiben unberührt."
                  : "Suche leeren, um das gesamte Archiv zu bereinigen.")
            Spacer()
            if !controller.trashedArchive.isEmpty {
                Button("Rückgängig (\(controller.trashedArchive.count))") {
                    controller.undoArchiveTrash()
                }
                .help("Die letzte Sammellöschung aus dem Papierkorb zurück ins Archiv holen.")
            }
        }
        .controlSize(.small)
        .disabled(!controller.canCleanArchive)
    }

    private var resultAndLogPanel: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Ergebnisse (\(visibleResults.count))").font(.headline).fixedSize()
                Spacer()
                TextField("Ergebnisse durchsuchen", text: $resultSearch)
                    .textFieldStyle(.roundedBorder)
                    .frame(maxWidth: 230)
                Menu {
                    Toggle("Archiv anzeigen", isOn: $showArchivedResults)
                    Button("Alle Ergebnisse mit fehlender Quelle archivieren …", action: confirmMissingArchive)
                        .disabled(controller.isRunning)
                    if !controller.lastArchiveBatch.isEmpty {
                        Button("Letzte Sammelarchivierung rückgängig machen (\(controller.lastArchiveBatch.count))") {
                            controller.undoArchiveBatch()
                        }
                    }
                    Divider()
                    Button("Ordner neu verknüpfen …", action: repairLinks).disabled(controller.isRunning)
                } label: { Label("Optionen", systemImage: "slider.horizontal.3") }
                .fixedSize()
            }
            if showArchivedResults { archiveActions }
            ScrollView {
                LazyVStack(spacing: 8) {
                    ForEach(visibleResults) { result in
                        HStack(spacing: 10) {
                            let reachable = FileManager.default.fileExists(atPath: result.sourceURL.path)
                            Image(systemName: reachable ? "checkmark.circle.fill" : "exclamationmark.triangle")
                                .foregroundStyle(reachable ? Color.green : Color.orange)
                                .accessibilityLabel(reachable ? "Quelle verfügbar" : "Quelle fehlt")
                            VStack(alignment: .leading, spacing: 2) {
                                Text(result.sourceURL.lastPathComponent).font(.body.weight(.medium)).lineLimit(1).truncationMode(.middle)
                                    .help(result.sourceURL.path)
                                Text((reachable ? "" : "Quelle fehlt · ") + result.sourceURL.deletingLastPathComponent().path)
                                    .font(.callout).foregroundStyle(reachable ? Color.secondary : Color.primary)
                                    .lineLimit(1).truncationMode(.middle).help(result.sourceURL.path)
                                Text("\(result.segmentCount) Segmente · \(result.speakerCount) Sprecher · \(result.outputs.keys.sorted().joined(separator: ", "))")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("Bearbeiten") { openEditor(result) }
                            Button { controller.reveal(result: result) } label: {
                                Label("Im Finder", systemImage: "folder").labelStyle(.iconOnly)
                            }.help("Im Finder anzeigen")
                            Menu {
                                if !reachable {
                                    Button("Ordner neu verknüpfen …", action: repairLinks).disabled(controller.isRunning)
                                }
                                Button(controller.isArchived(result) ? "Aus Archiv holen" : "Archivieren") {
                                    controller.toggleArchive(result)
                                }
                                Divider()
                                Button("Bearbeitungsstand löschen …", role: .destructive) {
                                    pendingResultDeletion = result
                                }
                            } label: {
                                Image(systemName: "ellipsis.circle")
                            }
                            .menuStyle(.borderlessButton)
                        }
                        .padding(10)
                        .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
                        .overlay(RoundedRectangle(cornerRadius: 8).stroke(.separator, lineWidth: 1))
                    }
                }
            }
            .frame(minHeight: 72, maxHeight: .infinity)
            if visibleResults.isEmpty {
                Text(resultSearch.isEmpty ? "Keine Ergebnisse in dieser Ansicht." : "Keine passenden Ergebnisse gefunden.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            DisclosureGroup("Aktivität") { logContent.frame(minHeight: 60, idealHeight: 100, maxHeight: 140) }
        }
    }

    private var logPanel: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Aktivität").font(.headline)
                Spacer()
                Button("Protokoll leeren") { controller.clearLog() }.disabled(controller.isRunning)
            }
            logContent
        }
    }

    private var logContent: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 8) {
                    ForEach(controller.logEntries) { entry in
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Text(Self.timeFormatter.string(from: entry.timestamp))
                                .font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary).frame(width: 62)
                            Circle().fill(color(for: entry.kind)).frame(width: 7, height: 7)
                            Text(entry.message).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                        }
                        .id(entry.id)
                    }
                }.padding(12)
            }
            .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(.separator, lineWidth: 1))
            .onChange(of: controller.logEntries) { entries in
                if let last = entries.last { proxy.scrollTo(last.id, anchor: .bottom) }
            }
        }
    }

    private var settings: TranscriptionSettings {
        TranscriptionSettings(
            engine: engine,
            language: TranscriptLanguage(rawValue: languageRaw) ?? .german,
            model: engine.model(for: selectedModel.wrappedValue),
            includeTimecodes: includeTimecodes,
            diarizationEnabled: engine == .standard && diarizationEnabled,
            speakerRange: SpeakerRange(rawValue: speakerRangeRaw) ?? .automatic,
            exactCount: exactCount,
            separation: SeparationPreset(rawValue: separationRaw) ?? .normal,
            outputFormats: selectedFormats,
            outputFolder: useSourceFolder ? nil : outputFolder
        )
    }

    private var selectedFormats: Set<OutputFormat> {
        var formats: Set<OutputFormat> = []
        if outputMarkdown { formats.insert(.markdown) }
        if outputVTT { formats.insert(.vtt) }
        if outputSRT { formats.insert(.srt) }
        if outputTXT { formats.insert(.txt) }
        if outputCSV { formats.insert(.csv) }
        return formats
    }

    private var visibleResults: [TranscriptionResult] {
        let query = resultSearch.trimmingCharacters(in: .whitespacesAndNewlines)
        return controller.results.filter { result in
            (showArchivedResults || !controller.isArchived(result))
                && (query.isEmpty
                    || result.sourceURL.lastPathComponent.localizedCaseInsensitiveContains(query)
                    || result.sourceURL.deletingLastPathComponent().path.localizedCaseInsensitiveContains(query))
        }
    }

    private var canRun: Bool {
        !controller.files.isEmpty && !selectedFormats.isEmpty && (useSourceFolder || outputFolder != nil)
    }

    private var selectionText: String {
        controller.files.isEmpty ? "Keine Dateien ausgewählt" : "\(controller.files.count) Datei\(controller.files.count == 1 ? "" : "en") ausgewählt"
    }

    private func selectFiles() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.allowedContentTypes = MediaFileSupport.openPanelContentTypes
        if panel.runModal() == .OK { controller.addFiles(panel.urls) }
    }

    private func selectOutputFolder() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        if panel.runModal() == .OK {
            outputFolder = panel.url
            BookmarkStore.saveOutputFolder(panel.url)
        }
    }

    private func importVTT() {
        let vttPanel = NSOpenPanel()
        vttPanel.allowedContentTypes = [UTType(filenameExtension: "vtt") ?? .plainText]
        guard vttPanel.runModal() == .OK, let vttURL = vttPanel.url else { return }
        let audioPanel = NSOpenPanel()
        audioPanel.message = "Optional: zugehörige Audio- oder Videodatei für die Wiedergabe wählen. Abbrechen importiert ohne Audio."
        audioPanel.allowedContentTypes = MediaFileSupport.openPanelContentTypes
        _ = audioPanel.runModal()
        do {
            let result = try controller.importVTT(vttURL: vttURL, audioURL: audioPanel.url)
            openEditor(result)
        } catch { controller.appendLog(error.localizedDescription, kind: .error) }
    }

    private func confirmMissingArchive() {
        let ids = ResultLibraryStore.missingSourceIDs(in: controller.results, excluding: controller.archivedResultIDs)
        let alert = NSAlert()
        guard !ids.isEmpty else {
            alert.messageText = "Keine fehlenden Quellen"
            alert.informativeText = "Alle nicht archivierten Ergebnisse haben eine erreichbare Quelle."
            alert.runModal()
            return
        }
        alert.messageText = ids.count == 1 ? "Ein Ergebnis archivieren?" : "\(ids.count) Ergebnisse archivieren?"
        alert.informativeText = "Das betrifft alle Ergebnisse mit fehlender Quelle, auch außerhalb der aktuellen Suche. Dateien auf getrennten Laufwerken zählen ebenfalls dazu. Es wird nichts gelöscht."
        alert.addButton(withTitle: "Archivieren")
        alert.addButton(withTitle: "Abbrechen").keyEquivalent = "\u{1b}"
        if alert.runModal() == .alertFirstButtonReturn {
            controller.archiveMissingSources(confirmed: ids)
        }
    }

    private func repairLinks() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.prompt = "Neu verknüpfen"
        panel.message = "Fehlende Quellen und zugehörige Exporte in diesem Ordner und seinen Unterordnern suchen. Eindeutige Treffer werden nach einer Sicherung verknüpft."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { repairReport = await controller.relink(in: url) }
    }

    private func openEditor(_ result: TranscriptionResult) {
        openWindow(value: result.documentURL.path)
    }

    private func receiveDrop(_ providers: [NSItemProvider]) -> Bool {
        var accepted = false
        for provider in providers where provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            accepted = true
            provider.loadDataRepresentation(forTypeIdentifier: UTType.fileURL.identifier) { data, _ in
                guard let data, let url = URL(dataRepresentation: data, relativeTo: nil) else { return }
                Task { @MainActor in controller.addFiles([url]) }
            }
        }
        return accepted
    }

    private func color(for kind: LogEntry.Kind) -> Color {
        switch kind { case .info: return .secondary; case .success: return .green; case .error: return .red }
    }

    private static let timeFormatter: DateFormatter = {
        let formatter = DateFormatter(); formatter.dateFormat = "HH:mm:ss"; return formatter
    }()
}
