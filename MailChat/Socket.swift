import Foundation
import Network

protocol Wire: AnyObject {
    func write(_ data: Data) async throws
    func read() async throws -> Data
}

final class Socket: Wire {
    let connection: NWConnection
    init(_ host: String, _ port: UInt16) {
        connection = NWConnection(host: NWEndpoint.Host(host), port: NWEndpoint.Port(rawValue: port)!, using: .tls)
        connection.start(queue: DispatchQueue(label: "mailchat.tls"))
    }

    private func timeout() -> DispatchWorkItem {
        let task = DispatchWorkItem { [connection] in connection.cancel() }
        DispatchQueue.global().asyncAfter(deadline: .now()+18, execute: task)
        return task
    }

    func write(_ data: Data) async throws {
        let timer = timeout()
        defer { timer.cancel() }
        try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void,Error>) in
            connection.send(content: data, completion: .contentProcessed { error in
                if error != nil { c.resume(throwing: MailError.connection) }
                else { c.resume() }
            })
        }
    }

    func read() async throws -> Data {
        let timer = timeout()
        defer { timer.cancel() }
        return try await withCheckedThrowingContinuation { c in
            connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { data, _, _, _ in
                if let data, !data.isEmpty { c.resume(returning: data) }
                else { c.resume(throwing: MailError.connection) }
            }
        }
    }
}
