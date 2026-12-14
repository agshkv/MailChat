import Foundation

final class Script: Wire {
    var bytes: Data
    var writes: [Data] = []
    init(_ data: Data) { bytes = data }
    func write(_ data: Data) async throws { writes.append(data) }
    func read() async throws -> Data {
        guard !bytes.isEmpty else { throw MailError.connection }
        let next = Data(bytes.prefix(13))
        bytes.removeFirst(next.count)
        return next
    }
}

@main
struct Check {
    static func main() async throws {
        let path = URL(fileURLWithPath: CommandLine.arguments[1])
        let raw = try Data(contentsOf: path)
        let a = "test-a@mail.ru", b = "test-b@ya.ru"
        precondition(!Login.valid("a\r\n@mail.ru"))
        precondition(!Login.valid("a@unknown.example"))
        precondition(Letter.decode(raw, owner: a, outgoing: false) == nil)
        let script = Script(Data("* OK [UIDVALIDITY 42] stable\r\nm1 OK selected\r\n* SEARCH 7\r\nm2 OK found\r\n* 1 FETCH (BODY[]<0> {\(raw.count)}\r\n".utf8) + raw + Data(")\r\nm3 OK done\r\n".utf8))
        let imap = MailSession(script)
        let epoch = try await imap.select("INBOX")
        let (page,cursor) = try await imap.page("INBOX", epoch: epoch, after: Cursor(epoch: 41, uid: 100), owner: b)
        precondition(page.count == 1 && page[0].text == "Привет 🌊\nHello" && cursor.uid == 7)
        var history = History()
        for _ in 0..<2 { history.merge(page, folder: "INBOX", cursor: cursor) }
        precondition(history.letters.count == 1)
        let reply = Letter(mid: "<" + UUID().uuidString.lowercased() + "@ya.ru>", peer: a, text: "Ответ 🌊\nOK", date: Date(), state: .queued)
        history.letters.append(reply)
        var restored = try JSONDecoder().decode(History.self, from: JSONEncoder().encode(history))
        restored.recover()
        precondition(restored.letters[1].state == .queued)
        restored.letters[1].state = .transmitting
        restored.recover()
        precondition(restored.letters[1].state == .uncertain)
        let mime = reply.mime(b)
        let smtp = Script(Data("220 ready\r\n250-ext\r\n250 OK\r\n334 user\r\n334 pass\r\n235 ok\r\n250 ok\r\n250 ok\r\n354 data\r\n250 accepted\r\n".utf8))
        let login = Login(address: b, password: UUID().uuidString)
        let session = MailSession(smtp)
        precondition(login.username == "test-b")
        precondition(Login(address: a, password: login.password).username == a)
        let denied = Script(Data("* OK ready\r\nm1 NO [AUTHENTICATIONFAILED] Invalid credentials\r\n".utf8))
        do {
            try await MailSession(denied).imapLogin(login)
            fatalError("IMAP failure ignored")
        } catch MailError.credentials {}
        let refused = Script(Data("220 ready\r\n250 ok\r\n334 user\r\n334 pass\r\n535 invalid\r\n".utf8))
        do {
            try await MailSession(refused).smtpLogin(login)
            fatalError("SMTP failure ignored")
        } catch MailError.credentials {}
        try await session.smtpLogin(login)
        try await session.prepare(login, a)
        try await session.submit(mime)
        precondition(smtp.writes.last == mime + Data(".\r\n".utf8))
        for (code, transient) in [(451,true),(550,false)] {
            let negative = MailSession(Script(Data("\(code) refused\r\n".utf8)))
            do {
                try await negative.submit(mime)
                fatalError("SMTP error ignored")
            } catch MailError.transient { precondition(transient) }
              catch MailError.rejected { precondition(!transient) }
        }
        let archive = Script(Data("* SEARCH\r\nm1 OK done\r\n+ go\r\nm2 OK done\r\n* SEARCH 1\r\nm3 OK done\r\n".utf8))
        let store = MailSession(archive)
        for _ in 0..<2 { try await store.store(reply, owner: b) }
        precondition(archive.writes.filter { $0 == mime + Data([13,10]) }.count == 1)
        try mime.write(to: path)
    }
}
