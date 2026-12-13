import Foundation

public protocol Store {
    func find(_ id: Int) -> String
}

public final class OrderStore: Store {
    private let client: ApiClient

    public init(client: ApiClient) {
        self.client = client
    }

    public func find(_ id: Int) -> String {
        guard id > 0 else { return "" }
        return client.get(path: "/orders/\(id)")
    }
}

struct ApiClient {
    func get(path: String) -> String {
        let url = URL(string: "https://api.example.com/v1/orders")
        return url?.absoluteString ?? path
    }
}
