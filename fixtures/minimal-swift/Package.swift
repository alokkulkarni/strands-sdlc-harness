// swift-tools-version:5.9
// minimal-swift: the swift-engineer's minimal fixture (M09 test 4). A Swift package with XCTest; no app
// target, so `swift test` runs it on any macOS host (the swift-engineer needs a macOS executor).
import PackageDescription

let package = Package(
    name: "Accounts",
    platforms: [.macOS(.v13), .iOS(.v16)],
    products: [.library(name: "Accounts", targets: ["Accounts"])],
    targets: [
        .target(name: "Accounts", swiftSettings: [.unsafeFlags(["-warnings-as-errors"])]),
        .testTarget(name: "AccountsTests", dependencies: ["Accounts"]),
    ]
)
