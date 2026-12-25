// StoreKit in Swift. There is no App Store here: no product is found, nothing was bought, and buying is not possible.
import Foundation

public enum StoreKitError: Error, Sendable { case unknown, userCancelled, networkError(URLError), systemError(any Error), notAvailableInStorefront, notEntitled, unsupported }

public enum VerificationResult<SignedType: Sendable>: Sendable {
  public enum VerificationError: Error, Sendable {
    case revokedCertificate, invalidCertificateChain, invalidDeviceVerification, invalidEncoding, invalidSignature, missingRequiredProperties
  }
  case unverified(SignedType, VerificationError)
  case verified(SignedType)
  public var payloadValue: SignedType {
    get throws {
      switch self {
      case .verified(let value): return value
      case .unverified(_, let error): throw error
      }
    }
  }
  public var unsafePayloadValue: SignedType {
    switch self { case .verified(let value), .unverified(let value, _): return value }
  }
}

public enum AppStore {
  public struct Environment: RawRepresentable, Hashable, Sendable {
    public let rawValue: String
    public init(rawValue: String) { self.rawValue = rawValue }
    public static let production = Environment(rawValue: "Production")
    public static let sandbox = Environment(rawValue: "Sandbox")
    public static let xcode = Environment(rawValue: "Xcode")
  }
  public static var canMakePayments: Bool { return false }
  public static var deviceVerificationID: UUID? { return nil }
  public static func sync() async throws { throw StoreKitError.notAvailableInStorefront }
}

public struct Product: Identifiable, Hashable, Sendable {
  public struct ProductType: RawRepresentable, Hashable, Codable, Sendable {
    public let rawValue: String
    public init(rawValue: String) { self.rawValue = rawValue }
    public static let consumable = ProductType(rawValue: "Consumable")
    public static let nonConsumable = ProductType(rawValue: "Non-Consumable")
    public static let nonRenewable = ProductType(rawValue: "Non-Renewing Subscription")
    public static let autoRenewable = ProductType(rawValue: "Auto-Renewable Subscription")
  }
  public enum PurchaseResult: Sendable { case success(VerificationResult<Transaction>), userCancelled, pending }
  public struct PurchaseOption: Hashable, Sendable {
    let name: String
    public static func quantity(_ quantity: Int) -> PurchaseOption { return PurchaseOption(name: "quantity \(quantity)") }
    public static func appAccountToken(_ token: UUID) -> PurchaseOption { return PurchaseOption(name: "token \(token)") }
    public static func simulatesAskToBuyInSandbox(_ on: Bool) -> PurchaseOption { return PurchaseOption(name: "ask \(on)") }
  }
  public enum PurchaseError: Error, Sendable { case invalidQuantity, productUnavailable, purchaseNotAllowed, ineligibleForOffer, invalidOfferIdentifier, invalidOfferPrice, invalidOfferSignature, missingOfferParameters }
  public let id: String
  public let type: ProductType
  public let displayName: String
  public let description: String
  public let price: Decimal
  public let displayPrice: String
  public let isFamilyShareable: Bool
  public static func products<Identifiers: Collection>(for identifiers: Identifiers) async throws -> [Product] where Identifiers.Element == String { return [] }
  public func purchase(options: Set<PurchaseOption> = []) async throws -> PurchaseResult { throw PurchaseError.productUnavailable }
}

public struct Transaction: Identifiable, Hashable, Sendable {
  public enum OwnershipKind { case purchased }
  public struct OfferType: RawRepresentable, Hashable, Sendable {
    public let rawValue: Int
    public init(rawValue: Int) { self.rawValue = rawValue }
    public static let introductory = OfferType(rawValue: 1)
    public static let promotional = OfferType(rawValue: 2)
    public static let code = OfferType(rawValue: 3)
    public static let winBack = OfferType(rawValue: 4)
  }
  public struct Offer: Hashable, Sendable {
    public struct PaymentMode: RawRepresentable, Hashable, Sendable {
      public let rawValue: String
      public init(rawValue: String) { self.rawValue = rawValue }
      public static let freeTrial = PaymentMode(rawValue: "FREE_TRIAL")
      public static let payAsYouGo = PaymentMode(rawValue: "PAY_AS_YOU_GO")
      public static let payUpFront = PaymentMode(rawValue: "PAY_UP_FRONT")
    }
    public let id: String?
    public let type: OfferType
    public let paymentMode: PaymentMode?
  }
  public struct RevocationReason: RawRepresentable, Hashable, Sendable {
    public let rawValue: Int
    public init(rawValue: Int) { self.rawValue = rawValue }
  }
  public let id: UInt64
  public let originalID: UInt64
  public let webOrderLineItemID: String?
  public let productID: String
  public let subscriptionGroupID: String?
  public let appBundleID: String
  public let purchaseDate: Date
  public let originalPurchaseDate: Date
  public let expirationDate: Date?
  public let purchasedQuantity: Int
  public let isUpgraded: Bool
  public let offer: Offer?
  public let revocationDate: Date?
  public let revocationReason: RevocationReason?
  public let productType: Product.ProductType
  public let appAccountToken: UUID?
  public let environment: AppStore.Environment
  public let deviceVerification: Data
  public let deviceVerificationNonce: UUID
  public let signedDate: Date
  public let jsonRepresentation: Data

  /// Transactions that have been or come in: none.
  public struct Transactions: AsyncSequence, Sendable {
    public typealias Element = VerificationResult<Transaction>
    public struct AsyncIterator: AsyncIteratorProtocol {
      var stream: AsyncStream<Element>.Iterator
      public mutating func next() async -> VerificationResult<Transaction>? { return await stream.next() }
    }
    let goesOn: Bool
    public func makeAsyncIterator() -> AsyncIterator {
      let goesOn = self.goesOn
      return AsyncIterator(stream: AsyncStream { if !goesOn { $0.finish() } }.makeAsyncIterator())
    }
  }
  public static var all: Transactions { return Transactions(goesOn: false) }
  public static var currentEntitlements: Transactions { return Transactions(goesOn: false) }
  public static var unfinished: Transactions { return Transactions(goesOn: false) }
  public static var updates: Transactions { return Transactions(goesOn: true) }
  public static func latest(for productID: String) async -> VerificationResult<Transaction>? { return nil }
  public static func currentEntitlement(for productID: String) async -> VerificationResult<Transaction>? { return nil }
  public func finish() async {}
}
