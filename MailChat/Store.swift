import SwiftUI
import Security
import OSLog
import Network

enum Vault {
    static var query: [String:Any] {
        [kSecClass as String:kSecClassGenericPassword,
         kSecAttrService as String:"MailChat.mail", kSecAttrAccount as String:"active"]
    }

    static func read() throws -> Login? {
        var q = query
        q[kSecReturnData as String] = true
        var item: CFTypeRef?
        let status = SecItemCopyMatching(q as CFDictionary, &item)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let bytes = item as? Data else { throw MailError.storage }
        let login = try JSONDecoder().decode(Login.self, from: bytes)
        guard login.valid else { throw MailError.storage }
        return login
    }

    static func save(_ login: Login) throws {
        var q = query
        q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        q[kSecValueData as String] = try JSONEncoder().encode(login)
        guard SecItemAdd(q as CFDictionary,nil) == errSecSuccess else { throw MailError.storage }
    }

    static func clear() throws {
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw MailError.storage }
    }
}

@MainActor
final class Store: ObservableObject {
    @Published private(set) var history = History()
    @Published private(set) var account = ""
    @Published private(set) var busy = false
    @Published private(set) var authReport: [String] = []
    @Published var issue: String?
    private let monitor = NWPathMonitor()
    private var failures = 0
    private var next = Date.distantPast
    private var foreground = true

    init() {
        do {
            if let login = try Vault.read() {
                history = try load(login.address)
                account = login.address
            }
        } catch { issue = String(localized: "Storage unavailable") }
        monitor.pathUpdateHandler = { [weak self] path in
            if path.status == .satisfied {
                Task { @MainActor in await self?.sync(force: true) }
            }
        }
        monitor.start(queue: DispatchQueue(label: "mailchat.path"))
    }

    func visible(_ value: Bool) {
        foreground = value
        if value { Task { await sync(force: true) } }
    }

    private func file(_ address: String) throws -> URL {
        guard Login.valid(address) else { throw MailError.invalid }
        var dir = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                              appropriateFor: nil, create: true).appendingPathComponent("History")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var flags = URLResourceValues()
        flags.isExcludedFromBackup = true
        try dir.setResourceValues(flags)
        return dir.appendingPathComponent(address + ".json")
    }

    private func load(_ address: String) throws -> History {
        let url = try file(address)
        guard FileManager.default.fileExists(atPath: url.path) else { return History() }
        var saved = try JSONDecoder().decode(History.self, from: Data(contentsOf: url))
        saved.recover()
        return saved
    }

    private func commit(_ edit: (inout History) -> Void) throws {
        var updated = history
        edit(&updated)
        do {
            try JSONEncoder().encode(updated).write(to: file(account), options: [.atomic, .completeFileProtection])
        } catch { throw MailError.storage }
        history = updated
    }

    private enum AuthStatus: String {
        case ok, inbox, credentials, timeout, tls, network, refused
        var message: String {
            switch self {
            case .ok: return String(localized: "Signed in")
            case .inbox: return String(localized: "Signed in, INBOX unavailable")
            case .credentials: return String(localized: "Sign-in rejected. Check login and app password.")
            case .timeout: return String(localized: "Connection timed out")
            case .tls: return String(localized: "TLS connection failed")
            case .network: return String(localized: "Network error")
            case .refused: return String(localized: "Access refused. Check mail permissions.")
            }
        }
    }

    private func check(_ login: Login, imap: Bool) async -> AuthStatus {
        let socket = Socket((imap ? "imap." : "smtp.") + login.provider, imap ? 993 : 465)
        defer { socket.connection.cancel() }
        let session = MailSession(socket)
        do {
            if imap {
                try await session.imapLogin(login)
                do { _ = try await session.select("INBOX") }
                catch MailError.rejected { return .inbox }
            } else {
                try await session.smtpLogin(login)
            }
            return .ok
        } catch MailError.credentials { return .credentials }
        catch MailError.timeout { return .timeout }
        catch MailError.tls { return .tls }
        catch MailError.connection { return .network }
        catch { return .refused }
    }

    func connect(_ address: String, _ password: String) async {
        guard !busy, account.isEmpty else { return }
        let login = Login(address: address, password: password)
        authReport = []
        guard login.valid else { issue = String(localized: "Check address and app password"); return }
        busy = true
        issue = nil
        let imap = await check(login, imap: true)
        authReport = ["IMAP · " + imap.message]
        let smtp = await check(login, imap: false)
        authReport.append("SMTP · " + smtp.message)
        busy = false
        Logger(subsystem: "MailChat", category: "auth").info("IMAP=\(imap.rawValue, privacy: .public) SMTP=\(smtp.rawValue, privacy: .public)")
        guard imap == .ok, smtp == .ok else { return }
        do {
            let saved = try load(address)
            try Vault.save(login)
            history = saved
            account = address
        } catch { issue = String(localized: "Storage unavailable"); return }
        await sync(force: true)
    }

    func disconnect() {
        guard !busy else { return }
        do {
            try Vault.clear()
            authReport = []
            account = ""
            history = History()
            issue = nil
        } catch { issue = String(localized: "Storage unavailable") }
    }

    func add(_ peer: String) -> Bool {
        guard Login.valid(peer), peer != account else { issue = String(localized: "Invalid address"); return false }
        do { try commit { $0.contacts.insert(peer) }; return true }
        catch { issue = String(localized: "Storage unavailable"); return false }
    }

    func queue(_ text: String, peer: String) -> Bool {
        guard history.contacts.contains(peer), Login.valid(peer), Letter.valid(text),
              let domain = account.split(separator: "@").last else {
            issue = String(localized: "Invalid message"); return false
        }
        let mid = "<" + UUID().uuidString.lowercased() + "@" + domain + ">"
        let item = Letter(mid: mid, peer: peer, text: text, date: Date(), state: .queued)
        do { try commit { $0.letters.append(item) } }
        catch { issue = String(localized: "Storage unavailable"); return false }
        Task { await sync(force: true) }
        return true
    }

    // Only append or update while a request is in flight. Indices stay stable.
    private func deliver(_ i: Int, _ login: Login) async throws {
        let item = history.letters[i]
        let socket = Socket("smtp." + login.provider,465)
        defer { socket.connection.cancel() }
        let session = MailSession(socket)
        try await session.smtpLogin(login)
        do {
            try await session.prepare(login,item.peer)
            try commit { $0.letters[i].state = .transmitting }
            try await session.submit(item.mime(account))
        } catch MailError.transient {
            // An explicit SMTP 4xx response permits retry. A lost response does not.
            try commit { $0.letters[i].state = .queued }
            throw MailError.transient
        } catch MailError.rejected {
            try commit { $0.letters[i].state = .rejected }
            return
        } catch {
            if history.letters[i].state == .transmitting {
                try commit { $0.letters[i].state = .uncertain }
            }
            throw error
        }
        try commit { $0.letters[i].state = .archiving }
    }

    private func replicate(_ login: Login) async throws {
        let socket = Socket("imap." + login.provider,993)
        defer { socket.connection.cancel() }
        let session = MailSession(socket)
        try await session.imapLogin(login)
        for folder in ["INBOX", MailSession.archive] {
            let epoch = try await session.select(folder)
            if folder == MailSession.archive {
                for i in history.letters.indices.filter({ history.letters[$0].state == .archiving }).prefix(20) {
                    try await session.store(history.letters[i],owner: account)
                    try commit { $0.letters[i].state = .accepted }
                }
            }
            let last = history.cursors[folder]
            let (items,cursor) = try await session.page(folder,epoch: epoch,after: last,owner: account)
            if last?.uid != cursor.uid || last?.epoch != epoch {
                try commit { $0.merge(items,folder: folder,cursor: cursor) }
            }
        }
    }

    func sync(force: Bool = false) async {
        guard foreground, !busy, !account.isEmpty, force || Date() >= next else { return }
        busy = true
        defer { busy = false }
        do {
            guard let login = try Vault.read(), login.address == account else { throw MailError.storage }
            var smtpFailure = false
            for i in history.letters.indices.filter({ history.letters[$0].state == .queued }).prefix(10) {
                guard foreground else { break }
                do { try await deliver(i,login) }
                catch MailError.storage { throw MailError.storage }
                catch { smtpFailure = true; break }
            }
            if foreground { try await replicate(login) }
            if smtpFailure { throw MailError.connection }
            failures = 0
            next = Date().addingTimeInterval(20)
            issue = nil
        } catch MailError.storage {
            issue = String(localized: "Storage unavailable")
        } catch {
            failures = min(failures+1, 6)
            next = Date().addingTimeInterval(5 * pow(2.0,Double(failures)))
            issue = String(localized: "Sync unavailable · retry scheduled")
        }
    }
}
