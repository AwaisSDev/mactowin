// mactowin compatibility runtime: a module named `SwiftUI` so that unchanged macOS
// sources (`import SwiftUI`) build on Windows. It re-exports SwiftCrossUI (native
// WinUI 3 on Windows, GTK on Linux) and fills the API gaps in this module.
// SPDX-License-Identifier: MIT
@_exported import SwiftCrossUI
@_exported import DefaultBackend
@_exported import Foundation
#if os(Windows)
@_exported import WinUIBackend
#elseif os(Linux)
@_exported import GtkBackend
#endif
import MacToWinSupport
