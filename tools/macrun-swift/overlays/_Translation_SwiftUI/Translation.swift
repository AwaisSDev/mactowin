// The system's translation window over a view. There is no translator here, so none opens.
import SwiftUI

extension View {
  public func translationPresentation(isPresented: Binding<Bool>, text: String, attachmentAnchor: PopoverAttachmentAnchor = .rect(.bounds),
                                      arrowEdge: Edge = .top, replacementAction: ((String) -> Void)? = nil) -> some View {
    onChange(of: isPresented.wrappedValue) { _, shown in if shown { isPresented.wrappedValue = false } }
  }
}
