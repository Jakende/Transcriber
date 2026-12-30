import Foundation

let defaults = UserDefaults(suiteName: "de.jakende.transcription-macos")!
let prefix = "transcription."
let keys = ["language","model","timecodes","diarization","exactCount","speakerRange","separation",
            "outputVTT","outputMarkdown","outputSRT","outputTXT","outputCSV","useSourceFolder",
            "showArchivedResults","podcastAutoTranscribe","archivedResultIDs","confirmedGlossaryTerms",
            "outputFolderBookmark","podcastDownloadFolderBookmark"]

func perform() throws -> Any {
    let input = try JSONSerialization.jsonObject(with: FileHandle.standardInput.readDataToEndOfFile())
    switch CommandLine.arguments[1] {
    case "read":
        var output: [String:Any] = [:]
        for key in keys {
            if key.hasSuffix("Bookmark") {
                if let data = defaults.data(forKey: prefix + key) {
                    var stale = false
                    output[key] = try? URL(resolvingBookmarkData: data, options: [.withoutUI, .withoutMounting, .withSecurityScope], relativeTo: nil, bookmarkDataIsStale: &stale).path
                }
            } else {
                output[key] = defaults.object(forKey: prefix + key)
            }
        }
        return output
    case "write":
        for (key, value) in input as? [String:Any] ?? [:] where keys.contains(key) {
            if key.hasSuffix("Bookmark"), let path = value as? String {
                if path.isEmpty { defaults.removeObject(forKey: prefix + key) }
                else {
                    let data = try URL(fileURLWithPath: path).bookmarkData(options: .withSecurityScope, includingResourceValuesForKeys: nil, relativeTo: nil)
                    defaults.set(data, forKey: prefix + key)
                }
            } else { defaults.set(value, forKey: prefix + key) }
        }
    case "queue":
        if let data = defaults.data(forKey: prefix + "pendingMediaRecords"),
           let rows = try JSONSerialization.jsonObject(with: data) as? [[String:Any]] {
            return rows.compactMap { row -> [String:Any]? in
                guard let url = URL(string: row["url"] as? String ?? "") else { return nil }
                var item: [String:Any] = ["path": url.path]
                item["podcast"] = row["podcastMetadata"]
                item["id"] = row["id"]
                return item
            }
        }
        return (defaults.stringArray(forKey: prefix + "pendingMediaPaths") ?? []).map { ["path": $0] }
    case "enqueue":
        let records = (input as? [[String:Any]] ?? []).map { item -> [String:Any] in
            var row: [String:Any] = ["url": URL(fileURLWithPath: item["path"] as! String).absoluteString,
                                     "id": item["id"] as? String ?? UUID().uuidString]
            row["podcastMetadata"] = item["podcast"]
            return row
        }
        defaults.set(try JSONSerialization.data(withJSONObject: records), forKey: prefix + "pendingMediaRecords")
        defaults.removeObject(forKey: prefix + "pendingMediaPaths")
    case "credentials":
        guard let pair = PodcastCredentialStore.credentials() else { return [:] as [String:String] }
        return ["key":pair.key, "secret":pair.secret]
    case "credentials-save":
        let pair = input as? [String:String] ?? [:]
        try PodcastCredentialStore.save(pair["key"] ?? "", for: PodcastCredentialStore.keyName)
        try PodcastCredentialStore.save(pair["secret"] ?? "", for: PodcastCredentialStore.secretName)
    default: throw CocoaError(.featureUnsupported)
    }
    defaults.synchronize()
    return ["ok":true]
}
do { FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: perform())) }
catch { FileHandle.standardError.write(Data(error.localizedDescription.utf8)); exit(1) }
