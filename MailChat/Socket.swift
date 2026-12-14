import Foundation
import Network

final class Socket: Wire {
    let connection: NWConnection
    init(_ host: String, _ port: UInt16) {
        connection = NWConnection(host: NWEndpoint.Host(host), port: NWEndpoint.Port(rawValue: port)!, using: .tls)
        connection.start(queue: DispatchQueue(label: "mailchat.tls"))
    }

    private static func failure(_ error: NWError?, _ deadline: DispatchTime) -> MailError {
        if DispatchTime.now() >= deadline { return .timeout }
        if case .tls? = error { return .tls }
        if case .posix(.ETIMEDOUT)? = error { return .timeout }
        return .connection
    }

    private func timeout() -> DispatchWorkItem {
        let task = DispatchWorkItem { [connection] in connection.cancel() }
        DispatchQueue.global().asyncAfter(deadline: .now()+18, execute: task)
        return task
    }

    func write(_ data: Data) async throws {
        let deadline = DispatchTime.now() + 18
        let timer = timeout()
        defer { timer.cancel() }
        try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void,Error>) in
            connection.send(content: data, completion: .contentProcessed { error in
                if error != nil { c.resume(throwing: Self.failure(error,deadline)) }
                else { c.resume() }
            })
        }
    }

    func read() async throws -> Data {
        let deadline = DispatchTime.now() + 18
        let timer = timeout()
        defer { timer.cancel() }
        return try await withCheckedThrowingContinuation { c in
            connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { data, _, _, error in
                if let data, !data.isEmpty { c.resume(returning: data) }
                else { c.resume(throwing: Self.failure(error,deadline)) }
            }
        }
    }
}
