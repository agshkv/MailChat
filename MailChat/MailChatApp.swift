import SwiftUI
import Network

struct Endpoint: Identifiable {
    var id: String { host + ":" + String(port) }
    let provider: String
    let kind: String
    let host: String
    let port: UInt16
    static let all = [
        Endpoint(provider: "Mail.ru", kind: "IMAP", host: "imap.mail.ru", port: 993),
        Endpoint(provider: "Mail.ru", kind: "SMTP", host: "smtp.mail.ru", port: 465),
        Endpoint(provider: "Yandex", kind: "IMAP", host: "imap.yandex.ru", port: 993),
        Endpoint(provider: "Yandex", kind: "SMTP", host: "smtp.yandex.ru", port: 465)
    ]
}

final class Probe: @unchecked Sendable {
    private let queue = DispatchQueue(label: "mailchat.probe")
    private let connection: NWConnection
    private var finished = false
    init(_ endpoint: Endpoint) {
        connection = NWConnection(host: NWEndpoint.Host(endpoint.host), port: NWEndpoint.Port(rawValue: endpoint.port)!, using: .tls)
    }
    func run() async -> String {
        await withCheckedContinuation { continuation in
            self.queue.async {
                let finish: @Sendable (String) -> Void = { result in
                    guard !self.finished else { return }
                    self.finished = true
                    self.connection.stateUpdateHandler = nil
                    self.connection.cancel()
                    continuation.resume(returning: result)
                }
                self.connection.stateUpdateHandler = { state in
                    switch state {
                    case .ready: finish("TLS OK")
                    case .failed(let error): finish(String(localized: "Error: ") + error.localizedDescription)
                    case .cancelled: finish(String(localized: "Cancelled"))
                    default: break
                    }
                }
                self.queue.asyncAfter(deadline: .now() + 10) { finish(String(localized: "Timeout")) }
                self.connection.start(queue: self.queue)
            }
        }
    }
}

@main
struct MailChatApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

struct RootView: View {
    var body: some View {
        TabView {
            NavigationStack {
                ContentUnavailableView("No conversations yet", systemImage: "bubble.left.and.bubble.right", description: Text("Mail transport is not connected in this build."))
                    .navigationTitle("Chats")
                    .toolbar {
                        NavigationLink(destination: DiagnosticsView()) {
                            Label("Diagnostics", systemImage: "antenna.radiowaves.left.and.right")
                        }
                    }
            }
            .tabItem { Label("Chats", systemImage: "bubble.left.and.bubble.right") }
            NavigationStack {
                ContentUnavailableView("No spaces yet", systemImage: "square.grid.2x2")
                    .navigationTitle("Spaces")
            }
            .tabItem { Label("Spaces", systemImage: "square.grid.2x2") }
        }
    }
}

struct DiagnosticsView: View {
    @State private var results: [String: String] = [:]
    @State private var running = false
    var body: some View {
        List {
            Section {
                ForEach(Endpoint.all) { endpoint in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(endpoint.provider + " · " + endpoint.kind).font(.headline)
                        Text(endpoint.id).font(.caption).foregroundStyle(.secondary)
                        Text(results[endpoint.id] ?? String(localized: "Not tested")).font(.caption).foregroundStyle(results[endpoint.id] == "TLS OK" ? Color.green : Color.secondary)
                    }
                }
            } footer: {
                Text("TLS connectivity only. Does not verify login, sending or receiving mail. Disable Wi-Fi and VPN to test mobile restrictions.")
            }
            Button {
                running = true
                results = [:]
                Task {
                    await withTaskGroup(of: (String, String).self) { group in
                        for endpoint in Endpoint.all {
                            group.addTask { (endpoint.id, await Probe(endpoint).run()) }
                        }
                        for await (id, result) in group { results[id] = result }
                    }
                    running = false
                }
            } label: {
                HStack {
                    Text("Test all endpoints")
                    if running { Spacer(); ProgressView() }
                }
            }.disabled(running)
        }
        .navigationTitle("Diagnostics")
    }
}
