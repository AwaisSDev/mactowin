// maclayer compatibility runtime: `import Combine`.
// Only the Combine names Mac apps use with SwiftUI are exposed (as aliases of SwiftCrossUI's
// implementations), so importing this never pulls SwiftCrossUI's view types into model code.
// SPDX-License-Identifier: MIT
@_exported import Foundation
@_exported import MacLayerFoundation
import SwiftCrossUI

public typealias ObservableObject = SwiftCrossUI.ObservableObject
public typealias Published = SwiftCrossUI.Published
