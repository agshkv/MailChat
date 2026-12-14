import Foundation

enum MailError: Error { case credentials, timeout, tls, invalid, connection, transient, rejected, storage }

struct Login: Codable {
    let address: String
    let password: String
    var domain: String { String(address.split(separator: "@").last ?? "") }
    var provider: String { ["ya.ru","yandex.ru","yandex.com"].contains(domain) ? "yandex.ru" : "mail.ru" }

    var username: String { provider == "yandex.ru" ? String(address.prefix { $0 != "@" }) : address }

    static func valid(_ value: String) -> Bool {
        guard value.utf8.allSatisfy({ $0 < 128 }), !value.contains(".."), !value.contains(".@") else { return false }
        let parts = value.components(separatedBy: "@")
        return parts.count == 2 && parts[0].range(of: #"^[a-z0-9_+-][a-z0-9_.+-]{0,63}\z"#, options: .regularExpression) != nil
            && ["mail.ru","inbox.ru","list.ru","bk.ru","internet.ru","ya.ru","yandex.ru","yandex.com"].contains(parts[1])
    }

    var valid: Bool {
        Self.valid(address) && (1...256).contains(password.utf8.count) && password.utf8.allSatisfy { (32...126).contains($0) }
    }
}

enum Delivery: String, Codable {
    case queued, transmitting, uncertain, rejected, archiving, accepted, received
}

struct Letter: Codable, Identifiable {
    let mid: String
    let peer: String
    let text: String
    let date: Date
    var state: Delivery
    var id: String { peer + (state == .received ? ":in:" : ":out:") + mid }

    static func valid(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && text.unicodeScalars.count <= 4000 &&
        text.unicodeScalars.allSatisfy {
            if [9,10,32,8205].contains($0.value) { return true }
            switch $0.properties.generalCategory {
            case .control, .format, .privateUse, .unassigned, .spaceSeparator, .lineSeparator, .paragraphSeparator: return false
            default: return true
            }
        }
    }

    static var formatter: DateFormatter {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(secondsFromGMT: 0)
        f.dateFormat = "EEE, dd MMM yyyy HH:mm:ss Z"
        return f
    }

    func mime(_ account: String) -> Data {
        let headers = ["From: " + account, "To: " + peer, "Subject: MailChat test v1",
                       "Date: " + Self.formatter.string(from: date), "Message-ID: " + mid,
                       "Content-Type: text/plain; charset=utf-8", "Content-Transfer-Encoding: base64",
                       "MIME-Version: 1.0", ""]
        let payload = Data((text + "\n").utf8).base64EncodedString(options: [.lineLength76Characters,.endLineWithCarriageReturn,.endLineWithLineFeed])
        return Data((headers.joined(separator: "\r\n") + "\r\n" + payload + "\r\n").utf8)
    }

    static func decode(_ data: Data, owner: String, outgoing: Bool) -> Letter? {
        guard data.count <= 32768, let raw = String(data: data, encoding: .utf8) else { return nil }
        let parts = raw.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n\n")
        guard parts.count == 2 else { return nil }
        var h: [String:String] = [:]
        let unfolded = parts[0].replacingOccurrences(of: "\n[ \t]+", with: " ", options: .regularExpression)
        for line in unfolded.components(separatedBy: "\n") {
            guard let sep = line.firstIndex(of: ":") else { return nil }
            let key = line[..<sep].lowercased()
            guard ["from","to","subject","message-id","date","content-type","content-transfer-encoding","content-disposition","x-mailchat-version"].contains(key) else { continue }
            guard h[key] == nil else { return nil }
            h[key] = String(line[line.index(after: sep)...]).trimmingCharacters(in: .whitespaces)
        }
        guard h["subject"] == "MailChat test v1", h["x-mailchat-version"] ?? "1" == "1",
              h["content-disposition"] == nil,
              h["content-type"]?.lowercased().filter({ ![" ","\""].contains($0) }) == "text/plain;charset=utf-8",
              h["content-transfer-encoding"]?.lowercased() == "base64",
              let from = h["from"]?.lowercased(), let to = h["to"]?.lowercased(),
              Login.valid(from), Login.valid(to), from != to, (outgoing ? from : to) == owner,
              let mid = h["message-id"], mid.range(of: #"^<[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}@[a-z.]+>\z"#, options: .regularExpression) != nil,
              let date = formatter.date(from: h["date"] ?? ""),
              let bytes = Data(base64Encoded: parts[1].replacingOccurrences(of: "\n", with: "")),
              var body = String(data: bytes, encoding: .utf8)?.replacingOccurrences(of: "\r\n", with: "\n") else { return nil }
        if body.last == "\n" { body.removeLast() }
        guard valid(body) else { return nil }
        return Letter(mid: mid, peer: outgoing ? to : from, text: body, date: date, state: outgoing ? .accepted : .received)
    }
}

struct Cursor: Codable {
    var epoch: Int
    var uid: Int
}

struct History: Codable {
    var letters: [Letter] = []
    var cursors: [String:Cursor] = [:]
    var contacts: Set<String> = []

    mutating func recover() {
        for i in letters.indices where letters[i].state == .transmitting { letters[i].state = .uncertain }
    }

    mutating func merge(_ page: [Letter], folder: String, cursor: Cursor) {
        var ids = Set(letters.map(\.id))
        for letter in page where ids.insert(letter.id).inserted {
            contacts.insert(letter.peer)
            letters.append(letter)
        }
        cursors[folder] = cursor
    }
}
