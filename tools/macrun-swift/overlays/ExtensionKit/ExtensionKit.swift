// Windows and views of app extensions. (No extension is ever found: see ExtensionFoundation.)
@_exported import ExtensionKit
@_exported import ExtensionFoundation
import AppKit
import SwiftUI

public protocol AppExtensionScene {
  associatedtype Body: AppExtensionScene
  var body: Body { get }
  func _makeScene(with id: String) -> PrimitiveAppExtensionScene?
}

extension AppExtensionScene {
  public func _makeScene(with id: String) -> PrimitiveAppExtensionScene? { return body._makeScene(with: id) }
}

extension Never: AppExtensionScene {}

public struct PrimitiveAppExtensionScene: AppExtensionScene {
  public typealias Body = Never
  let id: String
  let content: () -> AnyView
  let accept: (NSXPCConnection) -> Bool
  public init<Content: View>(id: String, @ViewBuilder content: @escaping () -> Content, onConnection: @escaping (NSXPCConnection) -> Bool) {
    self.id = id
    self.content = { AnyView(content()) }
    accept = onConnection
  }
  public var body: Never { fatalError("PrimitiveAppExtensionScene has no body") }
  public func _makeScene(with id: String) -> PrimitiveAppExtensionScene? { return id == self.id ? self : nil }
}

public struct AppExtensionSceneConfiguration: AppExtensionConfiguration {
  let make: (String) -> PrimitiveAppExtensionScene?
  let other: (any AppExtensionConfiguration)?
  public init<Scene: AppExtensionScene>(_ scene: @escaping @autoclosure () -> Scene) {
    make = { scene()._makeScene(with: $0) }
    other = nil
  }
  public init<Scene: AppExtensionScene, Configuration: AppExtensionConfiguration>(_ scene: @escaping @autoclosure () -> Scene, configuration: Configuration) {
    make = { scene()._makeScene(with: $0) }
    other = configuration
  }
  public func accept(connection: NSXPCConnection) -> Bool { return other?.accept(connection: connection) ?? false }
}

extension EXHostViewController {
  public struct Configuration {
    public var appExtension: AppExtensionIdentity
    public var sceneID: String
    public init(appExtension: AppExtensionIdentity, sceneID: String) { (self.appExtension, self.sceneID) = (appExtension, sceneID) }
  }
  private static var key: UInt8 = 0
  public var configuration: Configuration? {
    get { return objc_getAssociatedObject(self, &EXHostViewController.key) as? Configuration }
    set { objc_setAssociatedObject(self, &EXHostViewController.key, newValue, .OBJC_ASSOCIATION_RETAIN) }
  }
}
