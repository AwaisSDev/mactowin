//
//  Label+Resources.swift: labels with the pictures Xcode has names for. (mactowin)
//

#if canImport(DeveloperToolsSupport)
public import DeveloperToolsSupport

@available(OpenSwiftUI_v5_0, *)
extension Label where Title == Text, Icon == Image {
    nonisolated public init(_ titleKey: LocalizedStringKey, image resource: ImageResource) {
        self.init { Text(titleKey) } icon: { Image(resource) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, image resource: ImageResource) where S: StringProtocol {
        self.init { Text(title) } icon: { Image(resource) }
    }
}
#endif
