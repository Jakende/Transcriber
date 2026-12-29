import AppKit
import SwiftUI

struct VoiceScan: Decodable {
    struct Match: Identifiable, Decodable {
        let id, profile, title, path, speaker, transcript: String
        let start, end, score: Double
        let vector: [Double]
    }

    let matches: [Match]
    let processed, skipped, linked: Int
    let issues: [String]

    func adding(_ selection: Set<String>, to profiles: VoiceLibrary.Profiles) throws -> VoiceLibrary.Profiles {
        var next = profiles
        let items = matches.filter { selection.contains($0.id) }
        guard !items.isEmpty, items.count == selection.count else { throw VoiceLibrary.error("Auswahl ungültig.") }
        for match in items {
            guard next[match.profile] != nil, next[match.profile]?[match.id] == nil else {
                throw VoiceLibrary.error("Profil oder Referenz hat sich geändert.")
            }
            next[match.profile]?[match.id] = match.vector
        }
        try VoiceLibrary.validate(next)
        return next
    }

    static func referenceTitle(_ key: String) -> String {
        if key.hasPrefix("audio:") { return String(key.dropFirst(6)) }
        let parts = key.split(separator: ":", maxSplits: 3)
        if parts.count == 4 && parts.first == "scan" { return String(parts[3]) }
        return "Transkript nicht mehr verfügbar"
    }

    static func referenceDetail(_ key: String) -> String {
        let parts = key.split(separator: ":", maxSplits: 3)
        if parts.count == 4 && parts.first == "scan" { return "Ordnersuche · ab \(parts[2]) s" }
        return String(key.prefix(28))
    }
}

@MainActor
struct VoiceScanView: View {
    @Environment(\.dismiss) private var dismiss
    let runner: PythonTranscriptionRunner
    let profiles: VoiceLibrary.Profiles
    let onSave: (VoiceLibrary.Profiles, Int) -> Void
    @State private var result: VoiceScan?
    @State private var folder: URL?
    @State private var selected = Set<String>()
    @State private var progress = ""
    @State private var busy = false
    @State private var showIssues = false
    @State private var confirming = false
    @State private var error = ""
    @State private var player: AudioPlaybackController?
    @State private var playing = ""

    private var names: [String] { profiles.keys.sorted() }
    private var summary: String {
        names.compactMap { name in
            let n = result?.matches.filter { $0.profile == name && selected.contains($0.id) }.count ?? 0
            return n > 0 ? "\(name) · \(n)" : nil
        }.joined(separator: "\n")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Label("Stimmen im Ordner suchen", systemImage: "folder.badge.person.crop").font(.title2.bold())
                Spacer()
                if busy {
                    Button("Abbrechen") { runner.cancel() }
                } else {
                    Button("Ordner wählen …", action: choose)
                    Button("Schließen") { dismiss() }.keyboardShortcut(.cancelAction)
                }
            }
            if let folder {
                Text(folder.path).lineLimit(1).truncationMode(.middle).font(.caption).foregroundStyle(.secondary)
            }
            Divider()
            if busy {
                Spacer()
                VStack(spacing: 14) {
                    ProgressView()
                    Text(progress).lineLimit(2).truncationMode(.middle)
                }.frame(maxWidth: .infinity)
                Spacer()
            } else if let result {
                HStack {
                    Text("\(result.processed) geprüft · \(result.linked) Transkripte zugeordnet · \(result.skipped) übersprungen")
                    Spacer()
                    if !result.issues.isEmpty {
                        Button(showIssues ? "Zu den Treffern" : "Hinweise (\(result.issues.count))") { stop(); showIssues.toggle() }
                    }
                }
                if showIssues {
                    List(Array(result.issues.enumerated()), id: \.offset) { _, issue in Text(issue).textSelection(.enabled) }
                } else {
                    Text("Ähnlichkeit ist kein Sicherheitswert. Bitte die Hörproben vor dem Speichern prüfen.")
                        .font(.callout).foregroundStyle(.secondary)
                    List {
                        ForEach(names, id: \.self) { name in
                            group(name, matches: result.matches.filter { $0.profile == name })
                        }
                    }
                }
                HStack {
                    Text("\(selected.count) von \(result.matches.count) ausgewählt")
                    Button("Auswahl leeren") { selected.removeAll() }.disabled(selected.isEmpty)
                    Spacer()
                    Button("Auswahl bestätigen …") { confirming = true }
                        .disabled(selected.isEmpty || showIssues).buttonStyle(.borderedProminent)
                }
            } else {
                Spacer()
                VStack(spacing: 14) {
                    Image(systemName: "waveform").font(.largeTitle).foregroundStyle(Color.accentColor)
                    Text("Referenzen für alle \(profiles.count) Profile suchen").font(.headline)
                    Text("Die Suche prüft Audio und Video in allen Unterordnern. Markdown und Untertitel liefern Zeitmarken. Die zugehörige Aufnahme wird zuerst im selben Ordner gesucht. Ohne Ton ist kein Stimmvergleich möglich.")
                    Text("Die Verarbeitung bleibt lokal. Erst nach deiner Bestätigung werden Referenzen gespeichert.")
                        .foregroundStyle(.secondary)
                    Button("Ordner wählen und starten …", action: choose).buttonStyle(.borderedProminent)
                }.multilineTextAlignment(.center).frame(maxWidth: 490).frame(maxWidth: .infinity)
                Spacer()
            }
        }
        .padding(22).frame(width: 825, height: 525)
        .interactiveDismissDisabled(busy)
        .onDisappear { stop() }
        .alert("Referenzen speichern?", isPresented: $confirming) {
            Button("Speichern", action: commit)
            Button("Abbrechen", role: .cancel) {}
        } message: { Text(summary) }
        .alert("Ordnersuche", isPresented: Binding(get: { !error.isEmpty }, set: { if !$0 { error = "" } })) {
            Button("OK") { error = "" }
        } message: { Text(error) }
    }

    private func group(_ name: String, matches: [VoiceScan.Match]) -> some View {
        Section {
            ForEach(matches) { item in
                HStack {
                    Toggle("", isOn: Binding(get: { selected.contains(item.id) }, set: { on in
                        if on { selected.insert(item.id) } else { selected.remove(item.id) }
                    })).labelsHidden().accessibilityLabel(item.title)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.title).lineLimit(1).truncationMode(.middle).help(item.path)
                        Text([item.speaker, item.transcript].filter { !$0.isEmpty }.joined(separator: " · "))
                            .lineLimit(1).truncationMode(.middle).foregroundStyle(.secondary).font(.caption)
                        Text(String(format: "Ab %.1f s · %.1f s · Ähnlichkeit %.2f", item.start, item.end - item.start, item.score))
                            .font(.caption).monospacedDigit()
                    }
                    Spacer()
                    Button(playing == item.id ? "Stopp" : "Hörprobe") { preview(item) }.buttonStyle(.borderless)
                }.padding(.vertical, 4)
            }
        } header: {
            HStack {
                Text("\(name) · \(matches.count) Treffer").font(.headline)
                Spacer()
                if !matches.isEmpty {
                    let keys = Set(matches.map(\.id))
                    Button(keys.isSubset(of: selected) ? "Abwählen" : "Alle auswählen") {
                        if keys.isSubset(of: selected) { selected.subtract(keys) } else { selected.formUnion(keys) }
                    }.buttonStyle(.borderless)
                }
            }
        }
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Durchsuchen"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        stop()
        folder = url
        selected.removeAll()
        result = nil
        showIssues = false
        busy = true
        progress = "Suche wird vorbereitet …"
        Task {
            defer { busy = false }
            do {
                result = try await runner.scanVoices(in: url) { progress = $0 }
            } catch is CancellationError {
                folder = nil
            } catch { self.error = error.localizedDescription }
        }
    }

    private func stop() { player?.stop(); player = nil; playing = "" }

    private func preview(_ match: VoiceScan.Match) {
        let same = playing == match.id
        stop()
        guard !same else { return }
        guard FileManager.default.isReadableFile(atPath: match.path) else {
            error = "Die Originalaufnahme ist nicht verfügbar."
            return
        }
        let audio = AudioPlaybackController(url: URL(fileURLWithPath: match.path))
        player = audio
        playing = match.id
        audio.play(start: match.start, end: match.end, loop: true)
    }

    private func commit() {
        guard let result else { return }
        do {
            let next = try result.adding(selected, to: profiles)
            try VoiceLibrary.local.commit(next, replacing: profiles)
            onSave(next, selected.count)
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
