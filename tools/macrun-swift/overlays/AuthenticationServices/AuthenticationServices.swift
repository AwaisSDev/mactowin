// Signing in with a passkey or a security key. (The requests can be made; carrying them out says that there is nothing to do it with.)
@_exported import AuthenticationServices
import Foundation

public struct ASPublicKeyCredentialClientData: Equatable, Sendable {
  public enum CrossOriginValue: Equatable, Sendable { case crossOrigin, sameOriginWithAncestors }
  public var challenge: Data
  public var origin: String
  public var topOrigin: String?
  public var crossOrigin: CrossOriginValue?
  public init(challenge: Data, origin: String, topOrigin: String? = nil, crossOrigin: CrossOriginValue? = nil) {
    (self.challenge, self.origin, self.topOrigin, self.crossOrigin) = (challenge, origin, topOrigin, crossOrigin)
  }
}

extension ASAuthorizationPlatformPublicKeyCredentialProvider {
  public func createCredentialRegistrationRequest(clientData: ASPublicKeyCredentialClientData, name: String, userID: Data)
    -> ASAuthorizationPlatformPublicKeyCredentialRegistrationRequest {
    return createCredentialRegistrationRequest(withChallenge: clientData.challenge, name: name, userID: userID)
  }
  public func createCredentialAssertionRequest(clientData: ASPublicKeyCredentialClientData) -> ASAuthorizationPlatformPublicKeyCredentialAssertionRequest {
    return createCredentialAssertionRequest(withChallenge: clientData.challenge)
  }
}

extension ASAuthorizationSecurityKeyPublicKeyCredentialProvider {
  public func createCredentialRegistrationRequest(clientData: ASPublicKeyCredentialClientData, displayName: String, name: String, userID: Data)
    -> ASAuthorizationSecurityKeyPublicKeyCredentialRegistrationRequest {
    return createCredentialRegistrationRequest(withChallenge: clientData.challenge, displayName: displayName, name: name, userID: userID)
  }
  public func createCredentialAssertionRequest(clientData: ASPublicKeyCredentialClientData) -> ASAuthorizationSecurityKeyPublicKeyCredentialAssertionRequest {
    return createCredentialAssertionRequest(withChallenge: clientData.challenge)
  }
}
