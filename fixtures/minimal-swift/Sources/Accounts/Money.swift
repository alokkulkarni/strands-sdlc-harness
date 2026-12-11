import Foundation

/// An account as the accounts API returns it; money as `Decimal`, never `Double`.
public struct Account: Equatable, Sendable {
    public let id: Int
    public let owner: String
    public let balance: Decimal
    public let currency: String

    public init(id: Int, owner: String, balance: Decimal, currency: String) {
        self.id = id
        self.owner = owner
        self.balance = balance
        self.currency = currency
    }
}

public enum Money {
    /// "GBP 1250.50": two decimals, half-up rounding.
    public static func format(_ amount: Decimal, currency: String) -> String {
        var value = amount
        var rounded = Decimal()
        NSDecimalRound(&rounded, &value, 2, .plain)
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.minimumFractionDigits = 2
        formatter.maximumFractionDigits = 2
        formatter.numberStyle = .decimal
        formatter.usesGroupingSeparator = false
        return "\(currency) \(formatter.string(from: rounded as NSDecimalNumber) ?? "\(rounded)")"
    }
}
