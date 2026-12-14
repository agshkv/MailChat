import SwiftUI

struct RootView: View {
    @StateObject private var store = Store()
    @Environment(\.scenePhase) private var phase
    @Environment(\.colorScheme) private var scheme
    @State private var setup = false
    @State private var adding = false
    @State private var peer = ""
    @State private var path: [String] = []

    var body: some View {
        TabView {
            NavigationStack(path: $path) {
                VStack(spacing: 0) {
                    LinearGradient(colors: scheme == .dark ? [.orange,.pink,.purple,.mint] : [.mint,.teal,.cyan],
                                   startPoint: .leading,endPoint: .trailing).frame(height: 3)
                    if store.history.contacts.isEmpty {
                        ContentUnavailableView {
                            Label("No conversations yet",systemImage:"bubble.left.and.bubble.right")
                        } actions: {
                            Button { start() } label: { Text(LocalizedStringKey(store.account.isEmpty ? "Connect mail" : "New chat")) }
                        }
                    } else {
                        List(store.history.contacts.sorted(), id: \.self) { address in
                            NavigationLink(value: address) {
                                HStack {
                                    Text(String(address.prefix(1)).uppercased()).bold().foregroundStyle(.white)
                                        .frame(width: 44,height: 44).background(scheme == .dark ? Color.purple : .teal,in: Circle())
                                    VStack(alignment: .leading) {
                                        Text(address).lineLimit(1)
                                        Text(store.history.letters.filter { $0.peer == address }.max { $0.date < $1.date }?.text ?? "")
                                            .font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                                    }
                                }
                            }
                        }.listStyle(.plain).scrollContentBackground(.hidden).refreshable { await store.sync(force: true) }
                    }
                    if let issue = store.issue { Text(issue).font(.caption).padding(8) }
                }
                .background(scheme == .dark ? Color(red:0.082,green:0.075,blue:0.129) : Color(red:0.894,green:0.968,blue:0.961))
                .navigationTitle("Chats")
                .navigationDestination(for: String.self) { Conversation(peer: $0) }
                .toolbar {
                    Button { start() } label: { Label("New chat",systemImage:"plus") }
                    Button { setup = true } label: { Label("Account",systemImage:"gearshape") }
                }
                .alert("New chat",isPresented: $adding) {
                    TextField("Email",text: $peer).keyboardType(.emailAddress).textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button("Create") {
                        let value = peer.trimmingCharacters(in: .whitespaces).lowercased()
                        if store.add(value) { path.append(value) }
                    }
                    Button("Cancel",role:.cancel) {}
                }
                .sheet(isPresented: $setup) { AccountView() }
            }
            .tabItem { Label("Chats",systemImage:"bubble.left.and.bubble.right") }
            NavigationStack {
                ContentUnavailableView("No spaces yet",systemImage:"square.grid.2x2").navigationTitle("Spaces")
            }.tabItem { Label("Spaces",systemImage:"square.grid.2x2") }
        }
        .environmentObject(store)
        .tint(scheme == .dark ? Color(red:1,green:0.34,blue:0.66) : Color(red:0.03,green:0.49,blue:0.51))
        .onChange(of: phase) { store.visible(phase == .active) }
        .task {
            while !Task.isCancelled {
                await store.sync()
                try? await Task.sleep(for: .seconds(5))
            }
        }
    }

    private func start() {
        peer = ""
        if store.account.isEmpty { setup = true } else { adding = true }
    }
}

struct AccountView: View {
    @EnvironmentObject private var store: Store
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @State private var password = ""

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    if store.account.isEmpty {
                        TextField("Email",text:$address).keyboardType(.emailAddress).textInputAutocapitalization(.never).autocorrectionDisabled()
                        SecureField("App password",text:$password).textContentType(.password)
                        Button("Connect mail") {
                            let secret = password
                            password = ""
                            Task {
                                await store.connect(address.trimmingCharacters(in:.whitespaces).lowercased(),secret)
                                if !store.account.isEmpty { dismiss() }
                            }
                        }.disabled(store.busy || password.isEmpty)
                    } else {
                        Text(store.account)
                        Button("Disconnect",role:.destructive) { store.disconnect() }.disabled(store.busy)
                    }
                    if store.busy { ProgressView() }
                    ForEach(store.authReport, id: \.self) { Text($0).font(.caption) }
                    if let issue = store.issue { Text(issue).font(.caption) }
                } footer: {
                    Text("Mail.ru · Yandex. Use a test mailbox. No end-to-end encryption. Disconnect keeps local history and pending messages.")
                }
                Section {
                    NavigationLink("Diagnostics") { DiagnosticsView() }
                } footer: {
                    Text(verbatim: "MailChat " + (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""))
                }
            }
            .navigationTitle("Account")
            .toolbar { Button("Done") { dismiss() } }
        }
    }
}

extension Delivery {
    var label: LocalizedStringKey {
        switch self {
        case .queued: return "Queued"
        case .transmitting: return "Sending"
        case .uncertain: return "Unknown outcome · check mailbox"
        case .rejected: return "Rejected by SMTP"
        case .archiving: return "SMTP accepted · sync pending"
        case .accepted: return "SMTP accepted"
        case .received: return "Received via IMAP"
        }
    }
}

struct Conversation: View {
    @EnvironmentObject private var store: Store
    @Environment(\.colorScheme) private var scheme
    let peer: String
    @State private var draft = ""

    private var letters: [Letter] {
        store.history.letters.filter { $0.peer == peer }.sorted {
            if Int($0.date.timeIntervalSince1970) == Int($1.date.timeIntervalSince1970) {
                return $0.mid < $1.mid
            }
            return $0.date < $1.date
        }
    }

    var body: some View {
        let messages = letters
        VStack {
            Text("No end-to-end encryption").font(.caption).foregroundStyle(.secondary)
            ScrollViewReader { reader in
                ScrollView {
                    LazyVStack(spacing: 12) {
                        ForEach(messages) { item in
                            let incoming = item.state == .received
                            VStack(alignment:.leading,spacing:4) {
                                Text(item.text).textSelection(.enabled)
                                Text(item.state.label).foregroundStyle(.secondary).font(.caption2)
                            }
                            .padding(12)
                            .background(incoming ? Color.gray.opacity(0.13) : (scheme == .dark ? Color.purple : Color.teal).opacity(0.24),
                                        in: RoundedRectangle(cornerRadius: 18))
                            .frame(maxWidth:.infinity,alignment: incoming ? .leading : .trailing)
                            .id(item.id)
                        }
                    }.padding(.horizontal)
                }
                .refreshable { await store.sync(force:true) }
                .onChange(of: messages.last?.id, initial: true) {
                    if let last = messages.last { reader.scrollTo(last.id,anchor:.bottom) }
                }
            }
            if let issue = store.issue { Text(issue).font(.caption) }
            HStack {
                TextField("Message",text:$draft,axis:.vertical).lineLimit(1...5).textFieldStyle(.roundedBorder)
                Button {
                    if store.queue(draft,peer:peer) { draft = "" }
                } label: { Label("Send",systemImage:"arrow.up.circle.fill").labelStyle(.iconOnly).font(.title) }
                    .disabled(draft.isEmpty)
            }.padding(.horizontal).padding(.bottom,8)
        }
        .background(scheme == .dark ? Color(red:0.125,green:0.11,blue:0.173) : Color(red:0.973,green:1,blue:0.996))
        .navigationTitle(peer).navigationBarTitleDisplayMode(.inline)
    }
}
