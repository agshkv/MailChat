import Foundation

protocol Wire: AnyObject {
    func write(_ data: Data) async throws
    func read() async throws -> Data
}

// Each connection has exactly one caller and one command in flight.
final class MailSession {
    let wire: Wire
    private var buffer = Data()
    private var number = 0

    init(_ wire: Wire) { self.wire = wire }

    func send(_ line: String) async throws {
        try await wire.write(Data((line + "\r\n").utf8))
    }

    private func line() async throws -> String {
        while true {
            if let range = buffer.range(of: Data([13,10])) {
                let value = String(decoding: buffer[..<range.lowerBound], as: UTF8.self)
                buffer.removeSubrange(buffer.startIndex..<range.upperBound)
                return value
            }
            guard buffer.count < 1048576 else { throw MailError.invalid }
            buffer.append(try await wire.read())
        }
    }

    func smtp(_ command: String?, _ expected: [Int]) async throws {
        if let command { try await send(command) }
        for _ in 0..<100 {
            let response = try await line()
            guard let code = Int(response.prefix(3)) else { throw MailError.connection }
            if response.dropFirst(3).first == "-" { continue }
            if code == 535 { throw MailError.credentials }
            if (400...499).contains(code) { throw MailError.transient }
            if (500...599).contains(code) { throw MailError.rejected }
            guard expected.contains(code) else { throw MailError.connection }
            return
        }
        throw MailError.invalid
    }

    func smtpLogin(_ login: Login) async throws {
        guard login.valid else { throw MailError.invalid }
        try await smtp(nil,[220])
        try await smtp("EHLO [127.0.0.1]",[250])
        try await smtp("AUTH LOGIN",[334])
        try await smtp(Data(login.username.utf8).base64EncodedString(),[334])
        try await smtp(Data(login.password.utf8).base64EncodedString(),[235])
    }

    func prepare(_ login: Login, _ peer: String) async throws {
        guard Login.valid(peer) else { throw MailError.invalid }
        try await smtp("MAIL FROM:<" + login.address + ">",[250])
        try await smtp("RCPT TO:<" + peer + ">",[250,251])
        try await smtp("DATA",[354])
    }

    func submit(_ mime: Data) async throws {
        // Fixed headers and base64 body never start a line with a dot.
        try await wire.write(mime + Data(".\r\n".utf8))
        try await smtp(nil,[250])
    }

    struct Reply {
        var lines: [String] = []
        var literal: Data?
    }

    @discardableResult
    func imap(_ command: String, append: Data? = nil) async throws -> Reply {
        number += 1
        let tag = "m" + String(number)
        try await send(tag + " " + command)
        var reply = Reply()
        var pending = append
        for _ in 0..<2048 {
            let value = try await line()
            if value.hasPrefix(tag + " ") {
                guard value.split(separator: " ").dropFirst().first?.uppercased() == "OK", pending == nil else {
                    if command.hasPrefix("LOGIN ") {
                        let reason = value.lowercased()
                        if !["disabled","denied","blocked","not allowed","forbidden"].contains(where: { reason.contains($0) }),
                           ["authenticationfailed","invalid credentials","login failed","invalid password","authentication failed","auth failed"].contains(where: { reason.contains($0) }) {
                            throw MailError.credentials
                        }
                    }
                    throw MailError.rejected
                }
                return reply
            }
            if value.hasPrefix("+"), let bytes = pending {
                pending = nil
                try await wire.write(bytes + Data([13,10]))
            } else if value.hasSuffix("}"), let start = value.lastIndex(of: "{") {
                guard let size = Int(value[value.index(after:start)...].dropLast()), (0...32769).contains(size),
                      command.hasPrefix("UID FETCH "), reply.literal == nil else { throw MailError.invalid }
                while buffer.count < size { buffer.append(try await wire.read()) }
                reply.literal = Data(buffer.prefix(size))
                buffer.removeFirst(size)
            } else {
                reply.lines.append(value)
            }
        }
        throw MailError.invalid
    }

    func imapLogin(_ login: Login) async throws {
        guard login.valid, try await line().uppercased().hasPrefix("* OK") else { throw MailError.rejected }
        let password = login.password.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
        try await imap("LOGIN \"\(login.username)\" \"\(password)\"")
    }

    static let archive = "MailChat-Sent"

    func select(_ folder: String) async throws -> Int {
        let reply: Reply
        do { reply = try await imap("EXAMINE " + folder) }
        catch MailError.rejected where folder == Self.archive {
            _ = try? await imap("CREATE " + folder)
            reply = try await imap("EXAMINE " + folder)
        }
        for value in reply.lines {
            if let r = value.range(of: "[UIDVALIDITY ", options: .caseInsensitive),
               let epoch = Int(value[r.upperBound...].prefix(while: { $0.isNumber })) { return epoch }
        }
        throw MailError.invalid
    }

    private func search(_ criteria: String) async throws -> [Int] {
        let reply = try await imap("UID SEARCH " + criteria)
        guard let result = reply.lines.first(where: { $0.hasPrefix("* SEARCH") }) else { throw MailError.invalid }
        return try result.split(separator: " ").dropFirst(2).map {
            guard let uid = Int($0), uid > 0, uid <= 4294967295 else { throw MailError.invalid }
            return uid
        }
    }

    func store(_ letter: Letter, owner: String) async throws {
        let found = try await search("HEADER Message-ID \"\(letter.mid)\"")
        if found.isEmpty {
            let data = letter.mime(owner)
            try await imap("APPEND \(Self.archive) (\\Seen) {\(data.count)}", append: data)
        }
    }

    func page(_ folder: String, epoch: Int, after: Cursor?, owner: String) async throws -> ([Letter],Cursor) {
        var cursor = after ?? Cursor(epoch: epoch, uid: 0)
        if cursor.epoch != epoch { cursor = Cursor(epoch: epoch, uid: 0) }
        let ids = try await search("UID \(cursor.uid + 1):* HEADER Subject \"MailChat test v1\"")
        var items: [Letter] = []
        for uid in ids.sorted().filter({ $0 > cursor.uid }).prefix(30) {
            let result = try await imap("UID FETCH \(uid) (BODY.PEEK[]<0.32769>)")
            if let raw = result.literal, let letter = Letter.decode(raw, owner: owner, outgoing: folder == Self.archive) {
                items.append(letter)
            }
            cursor.uid = uid
        }
        return (items,cursor)
    }
}
