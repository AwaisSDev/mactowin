// mactowin's Swift overlay of QuartzCore.
@_exported import QuartzCore

extension CAFrameRateRange {
  /// How often to draw; 0 as the preferred rate leaves it to the system.
  public init(minimum: Float, maximum: Float, preferred: Float? = nil) {
    self.init()
    (self.minimum, self.maximum, self.preferred) = (minimum, maximum, preferred ?? 0)
  }
}
