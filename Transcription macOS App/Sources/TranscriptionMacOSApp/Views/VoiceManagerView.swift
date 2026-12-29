import AppKit
import SwiftUI
import UniformTypeIdentifiers

@MainActor
struct VoiceManagerView: View {
    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var controller: TranscriptionController
    @State private var profiles: VoiceLibrary.Profiles = [:]
    @State private var library: [VoiceReference] = []
    @State private var direct: [VoiceReference] = []
    @State private var selected = ""
    @State private var name = ""
    @State private var query = ""
    @State private var chosen = Set<String>()
    @State private var adding = false
    @State private var scanning = false
    @State private var busy = false
    @State private var status = ""
    @State private var error = ""
    @State private var playback: AudioPlaybackController?
    @State private var confirmation: Confirmation?

    private struct Confirmation: Identifiable {
        let id = UUID()
        let title: String
        let detail: String
        let action: () -> Void
    }

    private var names: [String] { profiles.keys.sorted { $0.localizedStandardCompare($1) == .orderedAscending } }
    private var target: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var all: [VoiceReference] { direct + library }
    private var owned: Set<String> { Set(profiles.values.flatMap { $0.keys }) }
    private var picked: [VoiceReference] { all.filter { chosen.contains($0.id) } }
    private var visible: [VoiceReference] {
        all.filter { query.isEmpty || [$0.title, $0.speaker, $0.date].joined(separator: " ").localizedCaseInsensitiveContains(query) }
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Label("Stimmprofile", systemImage: "person.wave.2").font(.title2.bold())
                Spacer()
                if !adding {
                    Button("Ordner durchsuchen …") { stop(); scanning = true }
                        .disabled(profiles.isEmpty)
                        .help("Vorhandene Stimmen in einem Ordner suchen")
                    Button("Importieren …", action: importProfiles)
                    Button("Exportieren …", action: exportProfiles).disabled(profiles.isEmpty)
                    Button("Schließen") { dismiss() }.keyboardShortcut(.cancelAction)
                } else {
                    Button("Zurück") { select(selected) }.disabled(busy)
                }
            }.padding()
            Divider()
            HStack(spacing: 0) {
                if !adding {
                    VStack(alignment: .leading) {
                        Button { select("") } label: { Label("Neues Profil", systemImage: "plus") }
                            .padding([.horizontal, .top])
                        List(names, id: \.self, selection: Binding<String?>(get: { selected }, set: { if let value = $0 { select(value) } })) { person in
                            VStack(alignment: .leading) {
                                Text(person).font(.headline)
                                Text("\(profiles[person]?.count ?? 0) Referenzen").font(.caption).foregroundStyle(.secondary)
                            }.padding(.vertical, 4)
                        }.listStyle(.sidebar)
                        Button("Neu laden") { reload() }.padding()
                    }.frame(width: 210)
                    Divider()
                }
                VStack(alignment: .leading, spacing: 12) {
                    if adding { sourcePicker.disabled(busy) } else { details }
                }.padding(20).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
            Divider()
            HStack {
                if busy { ProgressView().controlSize(.small) }
                Text(status.isEmpty ? "Lokal auf diesem Mac · Bestehende Transkripte bleiben unverändert." : status)
                    .font(.callout).foregroundStyle(.secondary).lineLimit(2)
                Spacer()
                if playback != nil { Button("Hörprobe stoppen") { stop() } }
                if busy { Button("Abbrechen") { controller.runner.cancel() } }
            }.padding()
        }
        .frame(width: 880, height: 570)
        .sheet(isPresented: $scanning) {
            VoiceScanView(runner: controller.runner, profiles: profiles) { updated, count in
                profiles = updated
                status = "\(count) bestätigte Referenzen gespeichert."
            }
        }
        .interactiveDismissDisabled(busy)
        .onAppear { reload() }
        .onDisappear { stop() }
        .alert(item: $confirmation) { c in
            Alert(title: Text(c.title), message: Text(c.detail),
                  primaryButton: .default(Text("Bestätigen"), action: c.action),
                  secondaryButton: .cancel(Text("Abbrechen")))
        }
        .alert("Stimmprofile", isPresented: Binding(get: { !error.isEmpty }, set: { if !$0 { error = "" } })) {
            Button("OK") { error = "" }
        } message: { Text(error) }
    }

    @ViewBuilder private var details: some View {
        Text(selected.isEmpty ? "Neues Profil" : selected).font(.title3.bold())
        HStack {
            TextField("Vor- und Nachname", text: $name)
            if !selected.isEmpty {
                Button("Umbenennen") {
                    var next = profiles
                    next[target] = next.removeValue(forKey: selected)
                    save(next, focus: target)
                }.disabled(target.isEmpty || profiles[target] != nil)
                Menu("Mehr") {
                    Menu("Zusammenführen mit") {
                        ForEach(names.filter { $0 != selected }, id: \.self) { other in
                            Button(other) {
                                confirmation = Confirmation(title: "Profile zusammenführen?", detail: "Alle Referenzen von „\(selected)“ werden „\(other)“ zugeordnet. Das Profil „\(selected)“ entfällt.") {
                                    var next = profiles
                                    let samples = next.removeValue(forKey: selected) ?? [:]
                                    next[other, default: [:]].merge(samples) { first, _ in first }
                                    save(next, focus: other)
                                }
                            }
                        }
                    }.disabled(names.count < 2)
                    Button("Profil löschen …", role: .destructive) {
                        confirmation = Confirmation(title: "„\(selected)“ löschen?", detail: "Alle Stimmreferenzen dieser Person werden entfernt.") {
                            var next = profiles
                            next.removeValue(forKey: selected)
                            save(next, focus: "")
                        }
                    }
                }.fixedSize()
            }
        }
        if selected.isEmpty && profiles[target] != nil {
            Text("Dieser Name existiert bereits. Wähle das Profil links aus.").foregroundStyle(.orange)
        }
        Button { stop(); adding = true; status = "" } label: {
            Label("Aufnahmen auswählen …", systemImage: "plus")
        }.buttonStyle(.borderedProminent)
            .disabled(target.isEmpty || (selected.isEmpty ? profiles[target] != nil : target != selected))
        if selected.isEmpty {
            Text("Wähle passende Stimmen aus mehreren gespeicherten Transkripten oder füge eigene Audiodateien hinzu. Das Profil entsteht mit der ersten bestätigten Referenz.")
                .foregroundStyle(.secondary)
            Spacer()
        } else {
            Divider()
            Text("Bestätigte Referenzen").font(.headline)
            List((profiles[selected] ?? [:]).keys.sorted(), id: \.self) { key in
                let ref = all.first { $0.id == key }
                HStack {
                    VStack(alignment: .leading) {
                        Text(ref?.title ?? VoiceScan.referenceTitle(key)).lineLimit(2)
                        Text(ref.map { $0.date + " · " + $0.speaker } ?? VoiceScan.referenceDetail(key)).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if let ref, ref.available, !ref.clips.isEmpty { Button("Hörprobe") { play(ref) } }
                    Button("Entfernen") {
                        let last = profiles[selected]?.count == 1
                        confirmation = Confirmation(title: "Referenz entfernen?", detail: last ? "Mit der letzten Referenz wird auch das Profil gelöscht." : "Die Originalaufnahme bleibt erhalten.") {
                            var next = profiles
                            next[selected]?.removeValue(forKey: key)
                            if last { next.removeValue(forKey: selected) }
                            save(next, focus: last ? "" : selected)
                        }
                    }
                }.padding(.vertical, 4).buttonStyle(.borderless)
            }
        }
    }

    @ViewBuilder private var sourcePicker: some View {
        Text("Referenzen für \(target)").font(.title3.bold())
        Text("Nur Abschnitte derselben Person bestätigen. Bei Aufnahmen ohne Zuordnung muss die Person allein sprechen. Die Hörprobe spielt den längsten Abschnitt.").font(.callout)
        HStack {
            TextField("Titel, Sprecher oder Datum suchen", text: $query)
            Button("Audiodateien hinzufügen …", action: addAudio)
            Button("Auswahl leeren") { chosen.removeAll() }.disabled(chosen.isEmpty)
        }
        List(visible) { ref in
            let unavailable = !ref.available || ref.seconds < 3 || owned.contains(ref.id)
            HStack {
                Toggle("", isOn: Binding(get: { chosen.contains(ref.id) }, set: { on in
                    if on { chosen.insert(ref.id) } else { chosen.remove(ref.id) }
                })).labelsHidden().disabled(unavailable)
                VStack(alignment: .leading, spacing: 3) {
                    Text(ref.title).lineLimit(1).truncationMode(.middle).help(ref.path)
                    Text([ref.speaker, ref.date, reason(ref)].filter { !$0.isEmpty }.joined(separator: " · "))
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                if ref.id.hasPrefix("audio:"), let i = direct.firstIndex(where: { $0.id == ref.id }) {
                    Text("Start (s)").font(.caption)
                    TextField("0", value: Binding(get: { direct[i].clips[0].start }, set: { value in
                        guard value.isFinite && value >= 0 && value <= 86400 else { return }
                        direct[i].clips = [SpeakerRegion(start: value, end: value + 8, speaker: "ref")]
                    }), format: .number).frame(width: 66).disabled(owned.contains(ref.id))
                }
                Button("Hörprobe") { play(ref) }.buttonStyle(.borderless).disabled(!ref.available || ref.clips.isEmpty)
            }.padding(.vertical, 4)
        }.overlay { if visible.isEmpty { Text("Keine passenden Aufnahmen").foregroundStyle(.secondary) } }
        HStack {
            Text("\(chosen.count) ausgewählt · einschließlich ausgeblendeter Treffer")
            Spacer()
            Button("Auswahl bestätigen und speichern", action: enroll).buttonStyle(.borderedProminent).disabled(chosen.isEmpty)
        }
    }

    private func reason(_ ref: VoiceReference) -> String {
        if let owner = names.first(where: { profiles[$0]?[ref.id] != nil }) { return "Gespeichert für " + owner }
        if !ref.available { return "Original fehlt" }
        if ref.seconds < 3 { return "Zu wenig Sprache" }
        return String(format: "%.1f s", ref.seconds)
    }

    private func stop() { playback?.stop(); playback = nil }

    private func play(_ ref: VoiceReference) {
        stop()
        guard let clip = ref.clips.first else { return }
        let player = AudioPlaybackController(url: URL(fileURLWithPath: ref.path))
        playback = player
        player.play(start: clip.start, end: min(clip.end, clip.start + 8))
    }

    private func select(_ person: String) {
        stop()
        chosen.removeAll()
        query = ""
        adding = false
        selected = person
        name = person
        status = ""
    }

    private func reload() {
        do {
            profiles = try VoiceLibrary.local.read()
            select(names.first ?? "")
            var seen = Set<String>()
            library = controller.results.compactMap { try? controller.runner.loadDocument(at: $0.documentURL) }
                .flatMap { VoiceReference.references($0) }.filter { seen.insert($0.id).inserted }
        } catch { self.error = error.localizedDescription }
    }

    private func save(_ next: VoiceLibrary.Profiles, focus: String) {
        do {
            try VoiceLibrary.local.commit(next, replacing: profiles)
            profiles = next
            select(focus)
            status = "Stimmprofile gespeichert."
        } catch { self.error = error.localizedDescription; status = "" }
    }

    private func addAudio() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.audio, .movie]
        panel.allowsMultipleSelection = true
        guard panel.runModal() == .OK else { return }
        query = ""
        for url in panel.urls {
            let size = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            let key = "audio:" + url.lastPathComponent + " · " + String(size)
            guard !direct.contains(where: { $0.id == key }) else { continue }
            direct.append(VoiceReference(id: key, path: url.path, title: url.lastPathComponent,
                speaker: "Einzelstimme · bis zu 8 s", date: "", clips: [SpeakerRegion(start: 0, end: 8, speaker: "ref")]))
        }
    }

    private func enroll() {
        let items = picked
        let person = target
        stop()
        busy = true
        status = "Stimmen werden verarbeitet …"
        Task {
            defer { busy = false }
            do {
                let samples = try await controller.runner.references(items) { status = $0 }
                var next = profiles
                next[person, default: [:]].merge(samples) { first, _ in first }
                save(next, focus: person)
            } catch { self.error = error.localizedDescription; status = "" }
        }
    }

    private func exportProfiles() {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.json]
        panel.nameFieldStringValue = "Stimmprofile.json"
        panel.message = "Alle Profile als unverschlüsselte Datei mit Namen und Stimmmerkmalen sichern."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            guard url.standardizedFileURL != VoiceLibrary.local.url.standardizedFileURL else { throw VoiceLibrary.error("Anderen Speicherort wählen.") }
            let archive = VoiceLibrary.Archive(model: VoiceLibrary.model, profiles: profiles)
            try JSONEncoder().encode(archive).write(to: url, options: .atomic)
            status = "Profile exportiert."
        } catch { self.error = error.localizedDescription }
    }

    private func importProfiles() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let next = try VoiceLibrary.importing(Data(contentsOf: url), into: profiles)
            confirmation = Confirmation(title: "Profile importieren?", detail: "Gleichnamige Profile werden ergänzt. Danach sind \(next.count) Profile vorhanden.") {
                save(next, focus: next.keys.sorted().first ?? "")
            }
        } catch { self.error = error.localizedDescription }
    }
}
