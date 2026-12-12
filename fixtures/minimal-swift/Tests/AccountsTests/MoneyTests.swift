import XCTest
@testable import Accounts

final class MoneyTests: XCTestCase {
    func test_REQ_ACC_001_AC1_formats_two_decimals() {
        XCTAssertEqual(Money.format(Decimal(string: "1250.5")!, currency: "GBP"), "GBP 1250.50")
    }

    func test_REQ_ACC_001_AC2_rounds_half_up() {
        XCTAssertEqual(Money.format(Decimal(string: "0.125")!, currency: "GBP"), "GBP 0.13")
    }
}
