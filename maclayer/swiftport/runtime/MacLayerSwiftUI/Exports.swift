// maclayer compatibility runtime: a module named `SwiftUI` so that unchanged macOS
// sources (`import SwiftUI`) build on Windows. It re-exports SwiftCrossUI (native
// WinUI 3 on Windows, GTK on Linux) and fills the API gaps in this module.
// SPDX-License-Identifier: MIT
@_exported import SwiftCrossUI
@_exported import DefaultBackend
@_exported import Foundation
@_exported import MacLayerFoundation
#if canImport(WinUIBackend)
@_exported import WinUIBackend
#elseif canImport(GtkBackend)
@_exported import GtkBackend
#elseif canImport(AppKitBackend)
@_exported import AppKitBackend
#endif
import MacLayerSupport
